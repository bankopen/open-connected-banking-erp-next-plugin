"""Helpers shared by the API modules.

The status / formatting helpers at the top are pure and have no side effects,
so they can be unit tested on their own.
"""
import re

import frappe
from frappe.utils import flt

# Matched against the key with everything but letters and digits removed, so
# "account_number", "accountNumber" and "Account-Number" all hit the same entry.
SENSITIVE_KEYS = {
    "authorization", "accesskey", "secretkey", "secret", "otp",
    "transactiontoken", "token", "accountnumber", "bankaccountnumber",
    "beneficiaryaccountnumber", "accountno", "bankaccountno", "password",
    "apikey", "key",
}

# Any key containing one of these is masked too, to catch names we have not seen.
SENSITIVE_FRAGMENTS = ("accountnumber", "accountno", "secret", "password", "otp", "token")


def _is_sensitive(key):
    k = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return k in SENSITIVE_KEYS or any(f in k for f in SENSITIVE_FRAGMENTS)


def extract_list(data, key):
    """Open's `data` is sometimes a bare array and sometimes an object that
    wraps a named array. Return the list either way."""
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get(key), list):
        return data[key]
    return []


def redact(value):
    """Copy of a request/response body that is safe to store."""
    if isinstance(value, dict):
        return {k: ("***" if _is_sensitive(k) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


# Only the IDs the spec and Open's own API sample agree on. Other banks are
# identified from the IFSC prefix. (HDFC/SBI ids conflict between the two.)
PARTNER_BANKS = {1: "ICICI", 3: "YES", 12: "AXIS"}

IFSC_BANKS = {
    "HDFC": "HDFC", "ICIC": "ICICI", "SBIN": "SBI", "UTIB": "AXIS",
    "YESB": "YES", "IDFB": "IDFC FIRST", "HSBC": "HSBC",
    "SIMB": "Standard Chartered", "KKBK": "Kotak",
}


def bank_label(acc):
    ifsc = (acc.get("ifsc") or "").strip().upper()
    if ifsc[:4] in IFSC_BANKS:
        return IFSC_BANKS[ifsc[:4]]
    pid = acc.get("partner_bank_id")
    if pid in PARTNER_BANKS:
        return PARTNER_BANKS[pid]
    return f"Partner {pid}" if pid else "Unknown"


def display_name(acc):
    """account_name, else identifier, else '<BANK> ****1234'. Open often
    returns blank or space-padded names."""
    name = (acc.get("account_name") or "").strip()
    if name:
        return name
    ident = (acc.get("identifier") or "").strip()
    if ident:
        return ident
    digits = "".join(ch for ch in str(acc.get("account_number") or "") if ch.isdigit())
    label = bank_label(acc)
    return f"{label} ****{digits[-4:]}" if digits else f"{label} (pending link)"


def to_amount(value):
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def norm_status(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


_PAID = {"success"}
_FAILED = {"failed", "returned", "cancelled", "canceled", "reversed"}
_ACTION = {"invalid_otp", "token_expired"}
_IN_FLIGHT = {
    "initiated", "request_initiated", "pending", "pending_from_bank",
    "pending_from_bank_otp_initiated", "otp_initiated", "sent_to_beneficiary",
    "in_process", "in_progress", "pending_for_approval", "scheduled",
}


def classify_status(value):
    """Line class from Open's normalised `status`. Anything not in Open's
    published status sheet is 'Review', never silently treated as paid."""
    s = norm_status(value)
    if s in _PAID:
        return "Paid"
    if s in _FAILED:
        return "Failed"
    if s in _ACTION:
        return "Action Needed"
    if s in _IN_FLIGHT:
        return "In Progress"
    return "Review"


def derive_status(classes, phase):
    """Batch status from line classes. phase: 'initiated' (OTP not yet
    submitted), 'submitted', or 'unknown' (outcome of a call unconfirmed)."""
    classes = [c or "Review" for c in classes]
    live = [c for c in classes if c != "Cancelled"]
    if not live:
        return "Cancelled"
    if all(c == "Failed" for c in live):
        return "Failed"
    if phase == "initiated":
        return "Awaiting OTP"
    if "Review" in live or "Action Needed" in live:
        return "Needs Review"
    if all(c in ("Paid", "Failed") for c in live):
        return "Completed" if all(c == "Paid" for c in live) else "Partially Completed"
    return "Needs Review" if phase == "unknown" else "Submitted"


def sandbox_enabled():
    """True only on sites that opt in via site_config.json:
    bench --site <site> set-config open_sandbox_enabled 1
    Production sites never set this, so all sandbox helpers stay inert."""
    return bool(frappe.conf.get("open_sandbox_enabled"))


def boot_session(bootinfo):
    bootinfo.open_sandbox = 1 if sandbox_enabled() else 0
    bootinfo.open_hrms = 1 if frappe.db.exists("DocType", "Expense Claim") else 0


def validate_settings_environment(doc, method=None):
    if sandbox_enabled():
        return
    if doc.environment == "Sandbox":
        frappe.throw("Sandbox mode is not available on this site. Set Environment to Production.")
    raw = doc.access_key or ""
    if raw and set(raw) == {"*"}:
        raw = doc.get_password("access_key", raise_exception=False) or ""
    if raw.startswith("sb_"):
        frappe.throw("Sandbox keys (sb_...) are not allowed on this site. Enter your Production keys.")


def set_payout_counts(doc, method=None):
    lines = doc.get("payout_lines") or []
    doc.payout_count = len(lines)
    doc.successful_payouts = len([l for l in lines if l.status_class == "Paid"])


def guard_payout_amounts(doc, method=None):
    """Once a payout has left Draft, line amounts must never change."""
    if doc.is_new() or doc.status == "Draft":
        return
    before = doc.get_doc_before_save()
    if not before:
        return
    old = {l.name: flt(l.amount) for l in before.get("payout_lines") or []}
    for l in doc.get("payout_lines") or []:
        if l.name in old and abs(old[l.name] - flt(l.amount)) > 0.005:
            frappe.throw(f"Line {l.idx}: the amount cannot be changed after the payout has been initiated.")
    if len(old) != len(doc.get("payout_lines") or []):
        frappe.throw("Payout lines cannot be added or removed after the payout has been initiated.")


def set_bank_display_name(doc, method=None):
    bank = (doc.get("bank_label") or "").strip()
    number = (doc.get("account_number_masked") or "").strip()
    doc.display_name = " - ".join(x for x in (bank, number) if x) or doc.name


def backfill_bank_display_names():
    for n in frappe.get_all("Open Bank Account", pluck="name"):
        d = frappe.get_doc("Open Bank Account", n)
        set_bank_display_name(d)
        frappe.db.set_value("Open Bank Account", n, "display_name", d.display_name, update_modified=False)
    frappe.db.commit()


def guard_payout_bills(doc, method=None):
    if doc.is_new() or doc.status == "Draft":
        return
    before = doc.get_doc_before_save()
    if not before:
        return
    key = lambda b: (b.bill_group or "", b.reference_name or "", round(flt(b.allocated_amount), 2))
    if sorted(key(b) for b in before.get("bills") or []) != sorted(key(b) for b in doc.get("bills") or []):
        frappe.throw("The bills on a payout cannot be changed after it has been initiated.")
