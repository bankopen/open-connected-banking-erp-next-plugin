"""Payouts: initiate -> OTP submit -> status polling -> Payment Entry.

Safety rules:
- A POST is never retried. A definitive 4xx puts the payout back to its prior
  state. A timeout / 5xx / no response means the outcome is UNKNOWN: the payout
  goes to Needs Review and "Check Status" asks Open (GET by batch id).
- The interim state (Initiating / Submitting) is committed BEFORE the POST, so
  a second click or a crash can never send the same batch twice.
- Open's normalised `status` decides paid/failed. bank_status_code is display only.
- A Payment Entry is created only for `Paid` lines that have a bank reference
  (or when an approver explicitly accepts a missing one).
"""
import json
import re
import uuid

import frappe
from frappe.utils import cint, flt, now_datetime, today

from open_banking_integration.api.client import OpenBankingClient, OpenBankingError
from open_banking_integration.utils import classify_status, derive_status, sandbox_enabled

DOCTYPE = "Open Payout"
INITIATE_PATH = "/v1/connected_banking/transfer/initiate"
SUBMIT_PATH = "/v1/connected_banking/transfer/submit"
STATUS_PATH = "/v1/connected_banking/transfer"

# From Open's Transaction Types sheet
TXN_TYPE_IDS = {"NEFT": 2, "RTGS": 3, "IMPS": 4, "ICICI To ICICI": 12, "ICICI Own Account": 23}
ICICI_ONLY_TYPES = {"ICICI To ICICI", "ICICI Own Account"}
BULK_BANKS = {1, 3, 12}              # ICICI, YES, Axis CIB (docs)
BENEFICIARY_REQUIRED_BANKS = {103}   # Axis RIB (partner banks sheet)
ICICI = 1
LEI_THRESHOLD = 500_000_000          # INR 50 crore, treated as batch total

MAKER = ("Open Payout Maker", "System Manager")
APPROVER = ("Open Payout Approver", "System Manager")
VIEWER = ("Open Payout Maker", "Open Payout Approver", "System Manager")
TERMINAL = ("Draft", "Cancelled", "Completed", "Failed", "Partially Completed")

IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCT_RE = re.compile(r"^[A-Za-z0-9]{6,20}$")
MIN_ACCOUNT_LENGTH = 9       # banks reject shorter numbers before the batch is accepted
LEI_RE = re.compile(r"^[A-Z0-9]{20}$")


# ----------------------------------------------------------- source documents
def _must_be_submitted(doctype, name, d):
    if not d:
        frappe.throw(f"{doctype} {name} was not found.")
    if d.docstatus != 1:
        frappe.throw(f"{doctype} {name} must be submitted.")


def source_info(doctype, name):
    """Party and outstanding amount for a payout source document."""
    if doctype == "Expense Claim" and not frappe.db.exists("DocType", "Expense Claim"):
        frappe.throw("Expense Claim is not available on this site because HRMS is not installed.")
    if doctype == "Purchase Invoice":
        d = frappe.db.get_value(doctype, name, ["docstatus", "supplier", "supplier_name", "outstanding_amount"], as_dict=True)
        _must_be_submitted(doctype, name, d)
        return {"party_type": "Supplier", "party": d.supplier, "party_name": d.supplier_name,
                "outstanding": flt(d.outstanding_amount)}
    if doctype == "Expense Claim":
        d = frappe.db.get_value(doctype, name, ["docstatus", "employee", "employee_name", "approval_status",
                                                "grand_total", "total_amount_reimbursed"], as_dict=True)
        _must_be_submitted(doctype, name, d)
        if d.approval_status != "Approved":
            frappe.throw(f"Expense Claim {name} is not Approved.")
        return {"party_type": "Employee", "party": d.employee, "party_name": d.employee_name,
                "outstanding": flt(d.grand_total) - flt(d.total_amount_reimbursed)}
    if doctype == "Journal Entry":
        d = frappe.db.get_value(doctype, name, ["docstatus"], as_dict=True)
        _must_be_submitted(doctype, name, d)
        rows = frappe.get_all("Journal Entry Account",
                              filters={"parent": name, "party": ["is", "set"], "credit_in_account_currency": [">", 0]},
                              fields=["party_type", "party"])
        parties = {(r.party_type, r.party) for r in rows}
        if len(parties) != 1:
            frappe.throw(f"Journal Entry {name} must have exactly one party (Supplier or Employee) credited.")
        party_type, party = parties.pop()
        if party_type not in ("Supplier", "Employee"):
            frappe.throw(f"Journal Entry {name}: party type {party_type} is not supported for payouts.")
        label = frappe.db.get_value(party_type, party, "supplier_name" if party_type == "Supplier" else "employee_name")
        # Outstanding for a JE is checked by ERPNext when the Payment Entry is created.
        return {"party_type": party_type, "party": party, "party_name": label, "outstanding": None}
    frappe.throw("Unsupported source document type.")


def _party_bank(party_type, party):
    rows = frappe.get_all("Bank Account", filters={"party_type": party_type, "party": party},
                          fields=["account_name", "bank_account_no", "branch_code"],
                          order_by="is_default desc, modified desc", limit=1)
    return rows[0] if rows else {}


@frappe.whitelist()
def get_source_info(doctype, name):
    frappe.only_for(VIEWER)
    info = source_info(doctype, name)
    bank = _party_bank(info["party_type"], info["party"])
    return {
        "party_type": info["party_type"], "party": info["party"],
        "vendor_name": bank.get("account_name") or info["party_name"],
        "bank_account_number": bank.get("bank_account_no"),
        "ifsc": (bank.get("branch_code") or "").upper() or None,
        "outstanding": info["outstanding"],
    }


# ------------------------------------------------------------------ validation
def validate_draft(doc):
    """Light checks on every save of a Draft."""
    seen, total = set(), 0.0
    for line in doc.payout_lines:
        line.ifsc = (line.ifsc or "").strip().upper()
        line.bank_account_number = (line.bank_account_number or "").strip()
        line.vendor_name = (line.vendor_name or "").strip()
        line.open_beneficiary_id = (line.open_beneficiary_id or "").strip()
        if line.get("is_bill_payment"):
            _validate_bill_line(doc, line)
        if flt(line.amount) <= 0:
            frappe.throw(f"Row {line.idx}: amount must be greater than zero.")
        if line.get("is_bill_payment"):
            total += flt(line.amount)
            continue
        if not line.source_name:
            frappe.throw(f"Row {line.idx}: Source Document is required.")
        key = (line.source_doctype, line.source_name)
        if key in seen:
            frappe.throw(f"Row {line.idx}: {line.source_doctype} {line.source_name} appears twice.")
        seen.add(key)
        info = source_info(line.source_doctype, line.source_name)
        line.party_type, line.party = info["party_type"], info["party"]
        total += flt(line.amount)
    groups = {l.bill_group for l in doc.payout_lines if l.get("is_bill_payment") and l.bill_group}
    doc.set("bills", [b for b in (doc.get("bills") or []) if b.bill_group in groups])
    doc.total_amount = total


def _blocked_by_other(source_doctype, source_name, exclude_parent):
    rows = frappe.db.sql(
        """select l.parent, l.status_class, l.payment_entry, p.status as pstatus
           from `tabOpen Payout Line` l join `tabOpen Payout` p on p.name = l.parent
           where l.source_doctype = %s and l.source_name = %s and l.parent != %s""",
        (source_doctype, source_name, exclude_parent), as_dict=True)
    for r in rows:
        if r.pstatus in ("Draft", "Cancelled"):
            continue
        cls = r.status_class or ""
        if cls in ("Failed", "Cancelled"):
            continue
        if cls == "Paid" and r.payment_entry:
            continue
        return r.parent
    return None


def _validate_for_initiate(doc, acc):
    env = frappe.db.get_single_value("Open Settings", "environment")
    if doc.environment and doc.environment != env:
        frappe.throw(f"This payout was created in {doc.environment}, but the site is now set to {env}. Create a new payout.")
    if (acc.status or "").strip().lower() != "active" or not acc.is_active_in_open:
        frappe.throw("The debit account is not active in Open.")
    if not acc.erp_bank_account:
        frappe.throw("The debit account is not linked to an ERPNext Bank Account yet. Open it under Bank Accounts, choose the ERPNext Bank Account (the Payment Entry is posted through it), save, and then try again.")
    lines, pid = doc.payout_lines, acc.partner_bank_id
    if not lines:
        frappe.throw("Add at least one payout line.")
    if len(lines) > 1 and pid not in BULK_BANKS:
        frappe.throw("This bank accepts only one payout line per batch. Only ICICI, YES and Axis CIB support bulk.")
    if doc.transaction_type not in TXN_TYPE_IDS:
        frappe.throw("Choose a transaction type.")
    if doc.transaction_type in ICICI_ONLY_TYPES and pid != ICICI:
        frappe.throw(f"{doc.transaction_type} is only available from an ICICI debit account.")
    for line in lines:
        row = f"Row {line.idx}: "
        if flt(line.amount) <= 0:
            frappe.throw(row + "amount must be greater than zero.")
        if pid in BENEFICIARY_REQUIRED_BANKS:
            if not line.open_beneficiary_id:
                frappe.throw(row + "this debit account (Axis RIB) requires an Open Beneficiary ID.")
        else:
            if not line.vendor_name:
                frappe.throw(row + "beneficiary name is required.")
            number = (line.bank_account_number or "").strip()
            if len(number) < MIN_ACCOUNT_LENGTH:
                frappe.throw(
                    f"Line {line.idx} ({line.vendor_name or 'beneficiary'}): the bank account number is "
                    f"missing or too short (at least {MIN_ACCOUNT_LENGTH} characters). Please correct it "
                    "on the supplier record or the line.")
            if not ACCT_RE.match(number):
                frappe.throw(row + "beneficiary account number looks invalid (6-20 letters/digits).")
            if not IFSC_RE.match(line.ifsc or ""):
                frappe.throw(row + "IFSC looks invalid (e.g. ICIC0000000).")
        if line.get("is_bill_payment"):
            _check_bills_available(doc, line, row)
            continue
        info = source_info(line.source_doctype, line.source_name)
        if info["outstanding"] is not None and flt(line.amount) > info["outstanding"] + 0.005:
            frappe.throw(f"{row}amount {flt(line.amount):,.2f} exceeds the outstanding {info['outstanding']:,.2f}.")
        other = _blocked_by_other(line.source_doctype, line.source_name, doc.name)
        if other:
            frappe.throw(f"{row}{line.source_doctype} {line.source_name} is already in payout {other}.")


# --------------------------------------------------------------------- helpers
def _save(doc):
    doc.flags.open_internal = True
    doc.save(ignore_permissions=True)


def _apply_payouts(doc, payouts):
    by_ref = {l.merchant_txn_ref_id: l for l in doc.payout_lines if l.merchant_txn_ref_id}
    seen = set()
    for p in payouts or []:
        line = by_ref.get(p.get("merchant_txn_ref_id"))
        if not line:
            continue
        seen.add(line.name)
        line.status = p.get("status")
        line.bank_status_code = p.get("bank_status_code") or None
        line.status_class = classify_status(p.get("status"))
        if p.get("open_txn_id"):
            line.open_txn_id = p["open_txn_id"]
        if p.get("bank_txn_ref_id"):
            line.bank_txn_ref_id = p["bank_txn_ref_id"]
        err = p.get("error")
        line.error_message = json.dumps(err)[:500] if err else None
    for line in doc.payout_lines:
        if line.merchant_txn_ref_id and line.name not in seen and line.status_class != "Cancelled":
            line.status_class = "Review"
            line.error_message = "Open did not return this payout."


def _after_failed_call(name, exc, back_to):
    definitive = bool(getattr(exc, "http_status", None) and 400 <= exc.http_status < 500)
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    doc.error_message = _msg(exc)
    doc.status = back_to if definitive else "Needs Review"
    if definitive and back_to == "Awaiting OTP":
        doc.submitted_by, doc.submitted_at = None, None
    _save(doc)
    frappe.db.commit()
    return {"ok": False, "status": doc.status, "definitive": definitive, "message": doc.error_message}


# -------------------------------------------------------------------- initiate
@frappe.whitelist()
def initiate(name):
    frappe.only_for(MAKER)
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    if doc.status != "Draft":
        frappe.throw("Only a Draft payout can be initiated.")
    acc = frappe.get_doc("Open Bank Account", doc.open_bank_account)
    _validate_for_initiate(doc, acc)
    client = OpenBankingClient()          # fails early if the site is not configured

    sandbox = sandbox_enabled()
    batch_id = f"{doc.name}-{uuid.uuid4().hex[:8]}"
    payouts = []
    for i, line in enumerate(doc.payout_lines, start=1):
        prefix = (line.test_prefix or "") if sandbox else ""
        line.merchant_txn_ref_id = f"{prefix}{doc.name}-{i}-{uuid.uuid4().hex[:6]}"
        line.status = line.bank_status_code = line.status_class = None
        line.open_txn_id = line.bank_txn_ref_id = line.error_message = None
        item = {"merchant_txn_ref_id": line.merchant_txn_ref_id, "amount": f"{flt(line.amount):.2f}"}
        if acc.partner_bank_id in BENEFICIARY_REQUIRED_BANKS:
            item["open_beneficiary_id"] = line.open_beneficiary_id
        else:
            item.update({"vendor_name": line.vendor_name, "bank_account_number": line.bank_account_number,
                         "ifsc": line.ifsc})
        if (line.remarks or "").strip():
            item["remarks"] = line.remarks.strip()
        payouts.append(item)
    payload = {"bank_account_id": acc.name, "merchant_transfer_batch_id": batch_id,
               "transaction_type_id": TXN_TYPE_IDS[doc.transaction_type], "payout_data": payouts}

    doc.merchant_transfer_batch_id = batch_id
    doc.status = "Initiating"
    doc.initiated_by, doc.initiated_at, doc.error_message = frappe.session.user, now_datetime(), None
    _save(doc)
    frappe.db.commit()                    # interim state is durable BEFORE the call

    try:
        body = client.parse(client.post(INITIATE_PATH, payload, batch_id=batch_id))
    except OpenBankingError as exc:
        return _after_failed_call(name, exc, back_to="Draft")

    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    _apply_payouts(doc, (body.get("data") or {}).get("payouts"))
    doc.status = derive_status([l.status_class for l in doc.payout_lines], "initiated")
    doc.last_checked_at = now_datetime()
    _save(doc)
    frappe.db.commit()
    return {"ok": True, "status": doc.status, "message": (f"Payout sent to the bank. Enter the OTP to approve it." if doc.status == "Awaiting OTP" else f"Payout sent to Open. Current status: {doc.status}. Use Refresh Status to check progress.")}


# ---------------------------------------------------------------------- submit
@frappe.whitelist()
def submit_otp(name, otp, transaction_token=None, bene_lei=None):
    frappe.only_for(APPROVER)
    otp = (otp or "").strip()
    if not otp:
        frappe.throw("Enter the OTP.")
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    if doc.status != "Awaiting OTP":
        frappe.throw("This payout is not awaiting an OTP.")
    user = frappe.session.user
    if user != "Administrator" and user == doc.initiated_by:
        frappe.throw("The person who initiated a payout cannot approve it.")
    acc = frappe.get_doc("Open Bank Account", doc.open_bank_account)

    payload = {"merchant_transfer_batch_id": doc.merchant_transfer_batch_id, "otp": otp}
    if acc.partner_bank_id == ICICI:
        token = (transaction_token or "").strip()
        if not token:
            frappe.throw("ICICI requires the transaction token that arrives with the OTP.")
        payload["transaction_token"] = token
        if flt(doc.total_amount) >= LEI_THRESHOLD:
            lei = (bene_lei or "").strip().upper()
            if not LEI_RE.match(lei):
                frappe.throw("Batches of INR 50 crore or more need the 20-character beneficiary LEI.")
            payload["bene_lei"] = lei
    client = OpenBankingClient()

    doc.status = "Submitting"
    doc.submitted_by, doc.submitted_at = user, now_datetime()
    _save(doc)
    frappe.db.commit()

    try:
        body = client.parse(client.post(SUBMIT_PATH, payload, batch_id=doc.merchant_transfer_batch_id))
    except OpenBankingError as exc:
        return _after_failed_call(name, exc, back_to="Awaiting OTP")

    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    _apply_payouts(doc, (body.get("data") or {}).get("payouts"))
    doc.status = derive_status([l.status_class for l in doc.payout_lines], "submitted")
    doc.last_checked_at = now_datetime()
    _save(doc)
    frappe.db.commit()
    created = process_paid_lines(name)
    return {"ok": True, "status": doc.status, "message": f"Submitted. Status: {doc.status}. Payment Entries created: {created}",
            "lines": _lines_result(name)}



def _lines_result(name):
    doc = frappe.get_doc(DOCTYPE, name)
    return [{"vendor_name": l.vendor_name, "amount": flt(l.amount), "status": l.status_class,
             "utr": l.get("bank_txn_ref_id") or "", "payment_entry": l.get("payment_entry") or ""}
            for l in doc.payout_lines]

# ----------------------------------------------------------------- status poll
def refresh_status(name):
    doc0 = frappe.get_doc(DOCTYPE, name)
    if not doc0.merchant_transfer_batch_id or doc0.status in TERMINAL:
        return {"ok": True, "status": doc0.status}
    client = OpenBankingClient()
    try:
        payouts = list(client.paginate(STATUS_PATH, "payouts", limit=100,
                                       extra_params={"merchant_transfer_batch_id": doc0.merchant_transfer_batch_id}))
    except OpenBankingError as exc:
        return {"ok": False, "status": doc0.status, "message": _msg(exc)}
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    if doc.status in TERMINAL:
        return {"ok": True, "status": doc.status}
    phase = ("initiated" if doc.status == "Awaiting OTP"
             else "submitted" if doc.status == "Submitted" else "unknown")
    _apply_payouts(doc, payouts)
    if phase == "unknown" and payouts and (doc.error_message or "").startswith("OPN_"):
        doc.error_message = "Initiate returned an error, but the batch exists in Open. Showing Open's current status."
    doc.status = derive_status([l.status_class for l in doc.payout_lines], phase)
    doc.last_checked_at = now_datetime()
    _save(doc)
    frappe.db.commit()
    created = process_paid_lines(name)
    return {"ok": True, "status": doc.status, "message": f"Status: {doc.status}. Payment Entries created: {created}",
            "lines": _lines_result(name)}


@frappe.whitelist()
def check_status(name):
    frappe.only_for(VIEWER)
    return refresh_status(name)


# ------------------------------------------------------------- payment entries
def _make_payment_entry(acc, line, reference_no):
    from erpnext.accounts.party import get_party_account

    ba = frappe.get_doc("Bank Account", acc.erp_bank_account)
    if not ba.account:
        frappe.throw(f"ERPNext Bank Account {ba.name} has no GL account.")
    amount = flt(line.amount)
    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Pay"
    pe.company = ba.company
    pe.posting_date = today()
    pe.party_type, pe.party = line.party_type, line.party
    pe.bank_account = ba.name
    pe.paid_from = ba.account
    pe.paid_to = get_party_account(line.party_type, line.party, ba.company)
    pe.paid_amount = pe.received_amount = amount
    pe.reference_no = reference_no
    pe.reference_date = today()
    if line.get("is_bill_payment"):
        for b in _bills_of(line):
            out = flt(frappe.db.get_value("Purchase Invoice", b.reference_name, "outstanding_amount"))
            if flt(b.allocated_amount) > out + 0.005:
                frappe.throw(f"Bill {b.reference_name} now has only {out:,.2f} outstanding, but {flt(b.allocated_amount):,.2f} "
                             "was paid at the bank for it. Adjust the allocation or record the payment manually.")
            pe.append("references", {"reference_doctype": "Purchase Invoice", "reference_name": b.reference_name,
                                     "allocated_amount": flt(b.allocated_amount)})
    else:
        pe.append("references", {"reference_doctype": line.source_doctype, "reference_name": line.source_name,
                                 "allocated_amount": amount})
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe.name


def process_paid_lines(name, allow_missing_reference=False):
    """Create Payment Entries for Paid lines. Per-line savepoint: one failure is
    stored on that line and never blocks the others."""
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    if not doc.submitted_at or doc.status not in ("Submitted", "Completed", "Partially Completed", "Needs Review"):
        return 0
    acc = frappe.get_doc("Open Bank Account", doc.open_bank_account)
    created = 0
    for line in doc.payout_lines:
        if line.status_class != "Paid" or line.payment_entry:
            continue
        ref = (line.bank_txn_ref_id or "").strip()
        if not ref and not allow_missing_reference:
            line.error_message = "Paid, but the bank returned no reference. Review it, then create the Payment Entry."
            continue
        try:
            frappe.db.savepoint("open_pe")
            line.payment_entry = _make_payment_entry(acc, line, ref or line.open_txn_id or line.merchant_txn_ref_id)
            line.error_message = None
            created += 1
        except Exception as exc:
            frappe.db.rollback(save_point="open_pe")
            line.error_message = f"Payment Entry failed: {exc}"[:500]
    _save(doc)
    frappe.db.commit()
    return created


@frappe.whitelist()
def create_payment_entries(name, allow_missing_reference=0):
    frappe.only_for(APPROVER)
    return {"ok": True, "message": f"Payment Entries created: {process_paid_lines(name, bool(cint(allow_missing_reference)))}"}


# ---------------------------------------------------------------------- cancel
@frappe.whitelist()
def cancel_payout(name):
    """Local only: Open has no cancel call, so an initiated batch's OTP just lapses."""
    frappe.only_for(VIEWER)
    doc = frappe.get_doc(DOCTYPE, name, for_update=True)
    if doc.status not in ("Draft", "Awaiting OTP"):
        frappe.throw("Only a Draft or Awaiting-OTP payout can be cancelled.")
    for line in doc.payout_lines:
        if line.merchant_txn_ref_id:
            line.status_class = "Cancelled"
    doc.status = "Cancelled"
    _save(doc)
    frappe.db.commit()
    return {"ok": True, "message": "Cancelled"}


@frappe.whitelist()
def refresh_many(names):
    """Refresh status for several payouts (list view button)."""
    import json
    done, errors = 0, []
    for n in json.loads(names):
        try:
            check_status(n)
            done += 1
        except Exception as exc:
            errors.append(f"{n}: {exc}"[:200])
    return {"refreshed": done, "errors": errors}


# ---- plain-language error messages -------------------------------------------
_FIELD_LABELS = {"bank_account_number": "bank account number", "ifsc": "IFSC code",
                 "vendor_name": "beneficiary name", "amount": "amount", "remarks": "remarks",
                 "merchant_txn_ref_id": "payment reference"}
_FRIENDLY_ERRORS = {
    "OPN_CB_FT_002": "The selected debit account is not recognised by Open. Run Sync Accounts and choose an active account.",
    "OPN_CB_AL_005": "Open could not identify your account. Check the keys in Open Settings and run Test Connection.",
    "OPN_CB_FT_003": "The bank did not confirm this payout straight away. Use Refresh Status to see the latest status.",
}


def _msg(exc):
    import re
    code = (getattr(exc, "code", None) or "").strip()
    text = str(exc or "").strip()
    if code and text.startswith(code):
        text = text[len(code):].strip()
    m = re.search(r"payout_data\[(\d+)\]:?\s*(\w+)\s*(.*)", text)
    if m:
        field = _FIELD_LABELS.get(m.group(2), m.group(2).replace("_", " "))
        detail = m.group(3).strip().rstrip(".")
        extra = f" ({detail})" if detail else ""
        return (f"Line {int(m.group(1)) + 1}: the beneficiary's {field} is missing or not valid{extra}. "
                "Please correct it on the payout line or the supplier record and try again.")
    if code in _FRIENDLY_ERRORS:
        return _FRIENDLY_ERRORS[code]
    return (text or "Open could not process this request.") + (f" (Ref: {code})" if code else "")


# ---------------------------------------------------------------- bill payments
def _bills_of(line):
    return frappe.get_all("Open Payout Bill", filters={"parent": line.parent, "bill_group": line.bill_group},
                          fields=["reference_name", "allocated_amount"], order_by="idx")


def _reserved_for_bill(bill, exclude_payout=None):
    """Amount of a bill already committed in other live payouts (initiated, not failed, not yet posted)."""
    ex = exclude_payout or ""
    live = """p.status not in ('Draft', 'Cancelled') and coalesce(l.status_class, '') not in ('Failed', 'Cancelled')
              and not (coalesce(l.status_class, '') = 'Paid' and coalesce(l.payment_entry, '') != '')"""
    a = frappe.db.sql(f"""select coalesce(sum(b.allocated_amount), 0) from `tabOpen Payout Bill` b
        join `tabOpen Payout` p on p.name = b.parent
        join `tabOpen Payout Line` l on l.parent = b.parent and l.bill_group = b.bill_group
        where b.reference_doctype = 'Purchase Invoice' and b.reference_name = %s and p.name != %s and {live}""",
        (bill, ex))[0][0]
    c = frappe.db.sql(f"""select coalesce(sum(l.amount), 0) from `tabOpen Payout Line` l
        join `tabOpen Payout` p on p.name = l.parent
        where l.source_doctype = 'Purchase Invoice' and l.source_name = %s and p.name != %s and {live}""",
        (bill, ex))[0][0]
    return flt(a) + flt(c)


def _validate_bill_line(doc, line):
    row = f"Row {line.idx}: "
    bills = [b for b in (doc.get("bills") or []) if b.bill_group and b.bill_group == line.bill_group]
    if not bills:
        frappe.throw(row + "select at least one bill (use Pay Bills).")
    seen_all = [b.reference_name for b in (doc.get("bills") or [])]
    suppliers, total = set(), 0.0
    for b in bills:
        if seen_all.count(b.reference_name) > 1:
            frappe.throw(f"{row}bill {b.reference_name} appears more than once in this payout.")
        if any(l.source_doctype == "Purchase Invoice" and l.source_name == b.reference_name and not l.get("is_bill_payment")
               for l in doc.payout_lines):
            frappe.throw(f"{row}bill {b.reference_name} is already used on another line of this payout.")
        d = frappe.db.get_value("Purchase Invoice", b.reference_name,
                                ["docstatus", "supplier", "outstanding_amount", "bill_no", "due_date", "currency"], as_dict=True)
        if not d:
            frappe.throw(f"{row}Purchase Invoice {b.reference_name} was not found.")
        if d.docstatus != 1:
            frappe.throw(f"{row}Purchase Invoice {b.reference_name} must be submitted.")
        if d.currency != "INR":
            frappe.throw(f"{row}only INR bills can be paid ({b.reference_name} is in {d.currency}).")
        b.reference_doctype = "Purchase Invoice"
        b.bill_no, b.due_date, b.outstanding = d.bill_no, d.due_date, flt(d.outstanding_amount)
        alloc = flt(b.allocated_amount)
        if alloc <= 0:
            frappe.throw(f"{row}the amount for {b.reference_name} must be greater than zero.")
        if alloc > b.outstanding + 0.005:
            frappe.throw(f"{row}the amount for {b.reference_name} ({alloc:,.2f}) is more than its outstanding ({b.outstanding:,.2f}).")
        suppliers.add(d.supplier)
        total += alloc
    if len(suppliers) != 1:
        frappe.throw(row + "all bills on one line must belong to the same supplier.")
    line.party_type, line.party = "Supplier", suppliers.pop()
    line.source_doctype, line.source_name = "Purchase Invoice", None
    line.is_bill_payment = 1
    line.amount = total
    names = [(b.bill_no or b.reference_name) for b in bills]
    line.bill_summary = f"{len(bills)} bill(s): " + ", ".join(names)
    if not (line.remarks or "").strip():
        line.remarks = re.sub(r"[^A-Za-z0-9 /-]", "", "Bills " + " ".join(names))[:40]


def _check_bills_available(doc, line, row):
    for b in _bills_of(line):
        out = flt(frappe.db.get_value("Purchase Invoice", b.reference_name, "outstanding_amount"))
        reserved = _reserved_for_bill(b.reference_name, doc.name)
        if flt(b.allocated_amount) > out - reserved + 0.005:
            frappe.throw(f"{row}bill {b.reference_name} has only {max(out - reserved, 0):,.2f} available now "
                         f"({out:,.2f} outstanding, {reserved:,.2f} already in other payouts). Update the amount.")


@frappe.whitelist()
def get_outstanding_bills(supplier, payout=None):
    frappe.only_for(VIEWER)
    rows = frappe.get_all("Purchase Invoice",
                          filters={"docstatus": 1, "supplier": supplier, "outstanding_amount": [">", 0], "on_hold": 0, "currency": "INR"},
                          fields=["name", "bill_no", "posting_date", "due_date", "outstanding_amount"],
                          order_by="due_date asc, posting_date asc", limit=500)
    bills = []
    for r in rows:
        available = flt(r.outstanding_amount) - _reserved_for_bill(r.name, payout)
        if available > 0.005:
            bills.append({"name": r.name, "bill_no": r.bill_no, "posting_date": r.posting_date, "due_date": r.due_date,
                          "outstanding": flt(r.outstanding_amount), "available": available})
    advance = frappe.db.sql("""select coalesce(sum(unallocated_amount), 0) from `tabPayment Entry`
        where docstatus = 1 and payment_type = 'Pay' and party_type = 'Supplier' and party = %s""", supplier)[0][0]
    return {"bills": bills, "unallocated_advance": flt(advance)}


@frappe.whitelist()
def get_party_bank_details(party_type, party):
    frappe.only_for(VIEWER)
    bank = _party_bank(party_type, party)
    name = frappe.db.get_value(party_type, party, "supplier_name" if party_type == "Supplier" else "employee_name")
    return {"vendor_name": bank.get("account_name") or name, "bank_account_number": bank.get("bank_account_no"),
            "ifsc": (bank.get("branch_code") or "").upper() or None}
