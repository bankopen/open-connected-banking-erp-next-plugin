import json

import frappe
from frappe.utils import flt

ROLES = ("System Manager", "Accounts Manager", "Accounts User")


def _request(name):
    frappe.only_for(ROLES)
    return frappe.get_doc("Open Statement Request", name)


def _gl_account(req):
    erp_ba = frappe.db.get_value("Open Bank Account", req.open_bank_account, "erp_bank_account")
    return frappe.db.get_value("Bank Account", erp_ba, "account")


def _find_payment_entry(gl_account, row):
    refs = [r for r in (row.bank_reference, row.transaction_id) if r]
    if not refs:
        return None
    debit = row.direction == "Debit"
    rows = frappe.get_all("Payment Entry", filters={
        "docstatus": 1,
        "reference_no": ["in", refs],
        "payment_type": "Pay" if debit else "Receive",
        "paid_from" if debit else "paid_to": gl_account,
        "clearance_date": ["is", "not set"],
    }, fields=["name", "paid_amount", "received_amount"])
    for pe in rows:
        amt = pe.paid_amount if debit else pe.received_amount
        if abs(flt(amt) - flt(row.amount)) < 0.005:
            return pe.name, flt(amt)
    return None


def _status(bank_transaction):
    if not bank_transaction:
        return "Unmatched"
    st = frappe.db.get_value("Bank Transaction", bank_transaction, "status")
    return "Matched" if st == "Reconciled" else "Unmatched"


def _sync(req):
    counts = {"matched": 0, "unmatched": 0}
    for row in req.statement_lines:
        status = _status(row.bank_transaction)
        if row.match_status != status:
            frappe.db.set_value("Open Statement Line", row.name, "match_status", status)
        counts["matched" if status == "Matched" else "unmatched"] += 1
    return counts


@frappe.whitelist()
def refresh_statement(name):
    req = _request(name)
    counts = _sync(req)
    frappe.db.commit()
    return counts


@frappe.whitelist()
def match_by_utr(name):
    from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
        reconcile_vouchers,
    )
    req = _request(name)
    gl = _gl_account(req)
    done, errors = 0, []
    for row in req.statement_lines:
        if not row.bank_transaction or _status(row.bank_transaction) == "Matched":
            continue
        found = _find_payment_entry(gl, row)
        if not found:
            continue
        pe, amount = found
        try:
            reconcile_vouchers(row.bank_transaction, json.dumps([{
                "payment_doctype": "Payment Entry", "payment_name": pe, "amount": amount,
            }]))
            done += 1
        except Exception as exc:
            errors.append(f"Line {row.line_no}: {exc}"[:200])
    counts = _sync(req)
    frappe.db.commit()
    return {"matched_now": done, "errors": errors, **counts}


@frappe.whitelist()
def remove_match(name, line_nos):
    from erpnext.accounts.doctype.bank_transaction.bank_transaction import unreconcile_transaction
    req = _request(name)
    wanted = {int(x) for x in json.loads(line_nos)}
    removed, errors = 0, []
    for row in req.statement_lines:
        if row.line_no in wanted and row.bank_transaction and _status(row.bank_transaction) == "Matched":
            try:
                unreconcile_transaction(row.bank_transaction)
                removed += 1
            except Exception as exc:
                errors.append(f"Line {row.line_no}: {exc}"[:200])
    counts = _sync(req)
    frappe.db.commit()
    return {"removed": removed, "errors": errors, **counts}
