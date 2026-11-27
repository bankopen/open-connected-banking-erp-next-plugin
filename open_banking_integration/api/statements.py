"""Statement fetch and import into ERPNext Bank Transaction.

- Window: Open allows at most 30 days per call. Longer ranges are split into
  windows of 29 days difference (30 days inclusive).
- Non-HDFC: 200 with inline statements.
- HDFC: 202 with only a request_id. We keep the request Pending and poll
  /ledger until it is ready (OPN_CB_ST_006 = not ready yet).
- Duplicates: a line is skipped if a non-cancelled Bank Transaction with the
  same (bank_account, transaction_id) exists, so overlapping ranges are safe.
"""
import hashlib

import frappe
from frappe.utils import add_days, date_diff, get_datetime, getdate, now_datetime

from open_banking_integration.api.client import OpenBankingClient, OpenBankingError
from open_banking_integration.utils import extract_list, to_amount

STATEMENTS_PATH = "/v1/connected_banking/statements"
LEDGER_PATH = "/v1/connected_banking/ledger"
REQUEST_DT = "Open Statement Request"
MAX_WINDOW_DAYS = 29
MAX_RANGE_DAYS = 366
PENDING_CODE = "OPN_CB_ST_006"
UNKNOWN_REQUEST_CODE = "OPN_CB_ST_005"
PENDING_TIMEOUT_HOURS = 24


def _windows(start, end):
    cur = start
    while cur <= end:
        stop = min(add_days(cur, MAX_WINDOW_DAYS), end)
        yield cur, stop
        cur = add_days(stop, 1)


def _line_key(line):
    tx_id = (line.get("transaction_id") or "").strip()
    if tx_id:
        return tx_id
    parts = ("transacted_date", "transaction_amount", "transaction_type",
             "closing_balance", "reference_number", "remarks")
    raw = "|".join(str(line.get(k) or "") for k in parts)
    return hashlib.sha1(raw.encode()).hexdigest()


def _stmt_row(line, bank_transaction=None, bt_status=None):
    kind = (line.get("transaction_type") or "").strip().lower()
    when = line.get("posted_date") or line.get("transacted_date") or line.get("value_date")
    return {
        "transaction_date": getdate(when) if when else None,
        "direction": "Credit" if kind == "credit" else "Debit",
        "amount": to_amount(line.get("transaction_amount")) or 0,
        "running_balance": to_amount(line.get("closing_balance")) or 0,
        "remarks": line.get("remarks") or "",
        "bank_reference": (line.get("reference_number") or "").strip(),
        "transaction_id": _line_key(line),
        "bank_transaction": bank_transaction,
        "match_status": "Matched" if bt_status == "Reconciled" else "Unmatched",
    }


def _import_lines(erp_bank_account, lines):
    ba = frappe.get_doc("Bank Account", erp_bank_account)
    currency = frappe.get_cached_value("Company", ba.company, "default_currency")
    result = {"imported": 0, "skipped": 0, "failed": 0, "errors": [], "rows": []}

    for line in lines:
        try:
            frappe.db.savepoint("open_line")
            amount = to_amount(line.get("transaction_amount"))
            kind = (line.get("transaction_type") or "").strip().lower()
            if amount is None or kind not in ("debit", "credit"):
                raise ValueError(f"Unusable amount/type for {line.get('transaction_id')}")
            when = line.get("posted_date") or line.get("transacted_date") or line.get("value_date")
            key = _line_key(line)

            existing = frappe.db.get_value("Bank Transaction", {
                "bank_account": erp_bank_account, "transaction_id": key, "docstatus": ["<", 2],
            }, ["name", "status"], as_dict=True)
            if existing:
                result["skipped"] += 1
                result["rows"].append(_stmt_row(line, existing.name, existing.status))
                continue

            doc = frappe.get_doc({
                "doctype": "Bank Transaction",
                "date": getdate(when),
                "bank_account": erp_bank_account,
                "company": ba.company,
                "currency": currency,
                "deposit": amount if kind == "credit" else 0,
                "withdrawal": amount if kind == "debit" else 0,
                "description": line.get("remarks") or "",
                "reference_number": (line.get("reference_number") or "").strip(),
                "transaction_id": key,
            })
            doc.insert(ignore_permissions=True)
            doc.submit()
            result["imported"] += 1
            result["rows"].append(_stmt_row(line, doc.name, doc.status))
        except Exception as exc:
            frappe.db.rollback(save_point="open_line")
            result["failed"] += 1
            try:
                result["rows"].append(_stmt_row(line))
            except Exception:
                pass
            if len(result["errors"]) < 5:
                result["errors"].append(f"{line.get('transaction_id')}: {exc}")
    return result


def _finish(req, lines, erp_bank_account):
    res = _import_lines(erp_bank_account, lines)
    req.update({
        "status": "Completed",
        "completed_at": now_datetime(),
        "lines_fetched": len(lines),
        "lines_imported": res["imported"],
        "lines_skipped": res["skipped"],
        "lines_failed": res["failed"],
        "error_message": "\n".join(res["errors"]) or None,
    })
    rows = res["rows"]
    req.set("statement_lines", [])
    for i, row in enumerate(rows, 1):
        req.append("statement_lines", {"line_no": i, **row})
    req.statement_net_amount = sum(
        (r["amount"] if r["direction"] == "Credit" else -r["amount"]) for r in rows)
    req.closing_balance = rows[-1]["running_balance"] if rows else 0
    req.save(ignore_permissions=True)


def _pages(client, path, params, first_body):
    """All statement lines, following next_cursor, starting from a parsed
    first page."""
    body = first_body
    lines = list(extract_list(body.get("data"), "statements"))
    for _ in range(200):
        pg = (body.get("meta") or {}).get("pagination") or {}
        cursor = pg.get("next_cursor")
        if not (pg.get("has_more") and cursor):
            return lines
        body = client.parse(client.get(path, {**params, "cursor": cursor}))
        lines.extend(extract_list(body.get("data"), "statements"))
    raise OpenBankingError("Statement pagination did not finish within 200 pages")


def _fetch_window(client, acc, start, end):
    req = frappe.get_doc({
        "doctype": REQUEST_DT, "open_bank_account": acc.name,
        "from_date": start, "to_date": end, "status": "Pending",
        "requested_at": now_datetime(), "requested_by": frappe.session.user,
    }).insert(ignore_permissions=True)
    params = {"bank_account_id": acc.name, "from_date": str(start), "to_date": str(end), "limit": 100}
    try:
        response = client.get(STATEMENTS_PATH, params)
        body = client.parse(response)
        data = body.get("data") or {}
        req.request_id = data.get("request_id")
        if response.status_code == 202 or data.get("statements") is None:
            req.mode = "Async"
        else:
            req.mode = "Inline"
            _finish(req, _pages(client, STATEMENTS_PATH, params, body), acc.erp_bank_account)
    except OpenBankingError as exc:
        req.status = "Failed"
        req.error_message = f"{exc.code or exc.http_status or ''} {exc}".strip()
    req.save(ignore_permissions=True)
    frappe.db.commit()
    return req


def _summary(req):
    return {k: req.get(k) for k in (
        "name", "from_date", "to_date", "mode", "status", "request_id",
        "lines_fetched", "lines_imported", "lines_skipped", "lines_failed", "error_message")}


def _run_windows(open_bank_account, windows):
    client = OpenBankingClient()
    acc = frappe.get_doc("Open Bank Account", open_bank_account)
    return [_summary(_fetch_window(client, acc, getdate(a), getdate(b))) for a, b in windows]


@frappe.whitelist()
def fetch_statement(open_bank_account, from_date, to_date):
    frappe.only_for(("System Manager", "Accounts Manager"))
    start, end = getdate(from_date), getdate(to_date)
    if end < start:
        frappe.throw("To Date cannot be before From Date.")
    if end > getdate():
        frappe.throw("To Date cannot be in the future.")
    if date_diff(end, start) > MAX_RANGE_DAYS:
        frappe.throw(f"Maximum range is {MAX_RANGE_DAYS} days per request.")
    acc = frappe.get_doc("Open Bank Account", open_bank_account)
    if not acc.erp_bank_account:
        frappe.throw("This bank account is not linked to an ERPNext Bank Account yet. Open it under Bank Accounts, choose the ERPNext Bank Account, save, and then fetch the statement again.")
    windows = [(str(a), str(b)) for a, b in _windows(start, end)]
    if len(windows) > 1:
        frappe.enqueue(_run_windows, queue="long", timeout=3600,
                       open_bank_account=open_bank_account, windows=windows)
        return {"queued": True, "windows": len(windows)}
    return {"queued": False, "results": _run_windows(open_bank_account, windows)}


def poll_request(name):
    """Check one pending (HDFC) request. Safe to call repeatedly."""
    req = frappe.get_doc(REQUEST_DT, name)
    if req.status != "Pending" or req.mode != "Async" or not req.request_id:
        return req.status
    req.retry_count = (req.retry_count or 0) + 1
    frappe.db.set_value(REQUEST_DT, name, "retry_count", req.retry_count)
    frappe.db.commit()
    acc = frappe.get_doc("Open Bank Account", req.open_bank_account)
    client = OpenBankingClient()
    params = {"request_id": req.request_id, "limit": 100}
    still_preparing = False
    try:
        body = client.parse(client.get(LEDGER_PATH, params))
        _finish(req, _pages(client, LEDGER_PATH, params, body), acc.erp_bank_account)
    except OpenBankingError as exc:
        if exc.code == PENDING_CODE:
            # The bank has not finished preparing the statement. Not an error,
            # but the request still has to age out eventually (below).
            still_preparing = True
        else:
            if exc.code == UNKNOWN_REQUEST_CODE:
                req.status = "Failed"
            req.error_message = f"{exc.code or exc.http_status or ''} {exc}".strip()
            req.save(ignore_permissions=True)
    age_h = (now_datetime() - get_datetime(req.requested_at)).total_seconds() / 3600
    if req.status == "Pending" and age_h > PENDING_TIMEOUT_HOURS:
        req.status = "Failed"
        req.error_message = (req.error_message or "") + f"\nTimed out after {PENDING_TIMEOUT_HOURS}h."
        req.save(ignore_permissions=True)
        still_preparing = False
    frappe.db.commit()
    return "Pending" if still_preparing else req.status


@frappe.whitelist()
def check_request(name):
    frappe.only_for(("System Manager", "Accounts Manager"))
    return {"status": poll_request(name)}


@frappe.whitelist()
def retry_pending():
    """Re-check every statement request still waiting on the bank (async banks such as HDFC)."""
    frappe.only_for(("System Manager", "Accounts Manager"))
    names = frappe.get_all("Open Statement Request", filters={"status": "Pending", "mode": "Async"}, pluck="name")
    errors = []
    for n in names:
        try:
            check_request(n)
        except Exception as exc:
            errors.append(f"{n}: {exc}"[:200])
    return {"checked": len(names), "errors": errors}
