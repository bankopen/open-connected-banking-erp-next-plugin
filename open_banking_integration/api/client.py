"""Single HTTP client for every Open Connected Banking call.

Rules from the integration spec v1.2:
- Authorization: Bearer <ACCESS_KEY>:<SECRET_KEY>  (colon-joined, no base64)
- sub_merchant_id is injected on EVERY call (GET and POST)
- GET: retry on 5xx / 429 / timeout, 3x, backoff 250ms -> 1s -> 4s
- POST: NEVER retried. After a timeout, check status with a GET instead.
"""
import json
import time
import uuid

import frappe
import requests
from frappe.utils import now_datetime

from open_banking_integration.utils import extract_list, redact

BACKOFF_SECONDS = (0.25, 1, 4)
GET_TIMEOUT = 30
POST_TIMEOUT = 60


class OpenBankingError(frappe.ValidationError):
    def __init__(self, message, code=None, http_status=None):
        super().__init__(message)
        self.code = code
        self.http_status = http_status


class OpenBankingClient:
    def __init__(self):
        s = frappe.get_single("Open Settings")
        access_key = s.get_password("access_key", raise_exception=False)
        secret_key = s.get_password("secret_key", raise_exception=False)
        if not (s.base_url and s.sub_merchant_id and access_key and secret_key):
            frappe.throw(
                "Open Banking Integration is not configured. Fill in Open Settings "
                "(Base URL, Sub-Merchant ID, Access Key, Secret Key).",
                title="Not configured",
            )
        self.base = s.base_url.rstrip("/")
        self.sub_merchant_id = s.sub_merchant_id.strip()
        self.log_request = bool(s.log_request_bodies)
        self.log_response = bool(s.log_response_bodies)
        self._headers = {
            "Authorization": f"Bearer {access_key.strip()}:{secret_key.strip()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get(self, path, params=None, batch_id=None):
        params = {**(params or {}), "sub_merchant_id": self.sub_merchant_id}
        last_error = None
        for attempt, wait in enumerate((0, *BACKOFF_SECONDS), start=1):
            if wait:
                time.sleep(wait)
            started = time.monotonic()
            try:
                response = requests.get(
                    self.base + path, headers=self._headers,
                    params=params, timeout=GET_TIMEOUT,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = exc
                self._log("GET", path, None, attempt, started, params, batch_id, str(exc))
                continue
            self._log("GET", path, response, attempt, started, params, batch_id)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                continue
            return response
        raise OpenBankingError(f"Open Banking API unreachable after retries: {last_error}")

    def post(self, path, payload, batch_id=None):
        """Never retried. If this raises on a timeout the request may still have
        been processed, so the caller must check with a GET before trying again."""
        payload = {**payload, "sub_merchant_id": self.sub_merchant_id}
        started = time.monotonic()
        try:
            response = requests.post(
                self.base + path, headers=self._headers,
                json=payload, timeout=POST_TIMEOUT,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            self._log("POST", path, None, 1, started, payload, batch_id, str(exc))
            raise OpenBankingError(
                "No response from Open. The request may still have been processed; "
                "check status with a GET before trying again."
            ) from exc
        self._log("POST", path, response, 1, started, payload, batch_id)
        return response

    @staticmethod
    def parse(response):
        """Return the response envelope, or raise OpenBankingError."""
        try:
            body = response.json()
        except ValueError:
            raise OpenBankingError(
                f"Open returned a non-JSON response (HTTP {response.status_code})",
                http_status=response.status_code,
            )
        if response.status_code >= 400 or body.get("status") not in ("success", None):
            err = body.get("error") or {}
            raise OpenBankingError(
                err.get("message") or f"Open API error (HTTP {response.status_code})",
                code=err.get("code"),
                http_status=response.status_code,
            )
        return body

    def paginate(self, path, list_key, limit=100, max_pages=200, extra_params=None):
        """Yield every item, following meta.pagination.next_cursor."""
        cursor = None
        for _ in range(max_pages):
            params = {**(extra_params or {}), "limit": limit}
            if cursor:
                params["cursor"] = cursor
            body = self.parse(self.get(path, params))
            yield from extract_list(body.get("data"), list_key)
            pg = (body.get("meta") or {}).get("pagination") or {}
            cursor = pg.get("next_cursor")
            if not (pg.get("has_more") and cursor):
                return
        raise OpenBankingError(f"Pagination did not finish within {max_pages} pages")

    def _log(self, method, path, response, attempt, started, sent, batch_id, error=None):
        """Audit log. Must never break the real call, so failures are swallowed."""
        try:
            envelope, code, message = None, None, error
            if response is not None:
                try:
                    envelope = response.json()
                    err = (envelope or {}).get("error") or {}
                    code = err.get("code")
                    message = err.get("message") or message
                except ValueError:
                    envelope = None
            frappe.get_doc({
                "doctype": "Open API Log",
                "request_time": now_datetime(),
                "method": method,
                "endpoint": path,
                "http_status": response.status_code if response is not None else 0,
                "envelope_status": (envelope or {}).get("status") if envelope else None,
                "error_code": code,
                "error_message": (message or "")[:500],
                "duration_ms": int((time.monotonic() - started) * 1000),
                "attempt": attempt,
                "batch_id": batch_id,
                "user": frappe.session.user,
                "correlation_id": str(uuid.uuid4()),
                "request_body": json.dumps(redact(sent), default=str) if self.log_request else None,
                "response_body": json.dumps(redact(envelope), default=str)
                if (self.log_response and envelope is not None) else None,
            }).insert(ignore_permissions=True)
            # Deliberately no commit here. There is one transaction per request,
            # so committing would make every other pending write durable too and
            # would release the savepoints the payout and statement code rely on.
            # Every call site commits on its own once the call has been handled.
        except Exception:
            frappe.log_error(title="Open API log write failed")
