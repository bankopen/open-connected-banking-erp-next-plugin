import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

BT_FIELDS = ["name", "date", "withdrawal", "status"]


def execute(filters=None):
    filters = frappe._dict(filters or {})
    return get_columns(), get_data(filters)


def get_columns():
    return [
        {"fieldname": "payout", "label": _("Payout"), "fieldtype": "Link", "options": "Open Payout", "width": 130},
        {"fieldname": "payout_date", "label": _("Payout Date"), "fieldtype": "Date", "width": 100},
        {"fieldname": "source_doctype", "label": _("Source Type"), "fieldtype": "Data", "width": 120},
        {"fieldname": "source_name", "label": _("Source"), "fieldtype": "Dynamic Link", "options": "source_doctype", "width": 150},
        {"fieldname": "party", "label": _("Party"), "fieldtype": "Data", "width": 140},
        {"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "status_class", "label": _("Payout Status"), "fieldtype": "Data", "width": 110},
        {"fieldname": "utr", "label": _("Bank Reference (UTR)"), "fieldtype": "Data", "width": 160},
        {"fieldname": "payment_entry", "label": _("Payment Entry"), "fieldtype": "Link", "options": "Payment Entry", "width": 150},
        {"fieldname": "bank_transaction", "label": _("Bank Transaction"), "fieldtype": "Link", "options": "Bank Transaction", "width": 150},
        {"fieldname": "bank_date", "label": _("Bank Date"), "fieldtype": "Date", "width": 100},
        {"fieldname": "bank_amount", "label": _("Bank Debit"), "fieldtype": "Currency", "width": 110},
        {"fieldname": "bank_status", "label": _("Bank Txn Status"), "fieldtype": "Data", "width": 110},
        {"fieldname": "match", "label": _("Match Result"), "fieldtype": "Data", "width": 190},
    ]


def get_data(f):
    conds = ["p.docstatus < 2"]
    vals = {}
    if f.get("open_bank_account"):
        conds.append("p.open_bank_account = %(acc)s")
        vals["acc"] = f.open_bank_account
    if f.get("from_date"):
        conds.append("DATE(p.creation) >= %(fd)s")
        vals["fd"] = f.from_date
    if f.get("to_date"):
        conds.append("DATE(p.creation) <= %(td)s")
        vals["td"] = f.to_date
    if f.get("status_class"):
        conds.append("l.status_class = %(sc)s")
        vals["sc"] = f.status_class

    rows = frappe.db.sql(
        f"""select p.name as payout, p.open_bank_account, p.creation, p.initiated_at,
                   l.source_doctype, l.source_name, l.party, l.vendor_name, l.amount,
                   l.status_class, l.bank_txn_ref_id as utr, l.payment_entry
            from `tabOpen Payout Line` l join `tabOpen Payout` p on p.name = l.parent
            where {' and '.join(conds)}
            order by p.creation desc, l.idx""",
        vals, as_dict=True,
    )

    erp_ba = {a.name: a.erp_bank_account for a in frappe.get_all("Open Bank Account", fields=["name", "erp_bank_account"])}
    used = set()
    out = []
    for r in rows:
        row = {
            "payout": r.payout, "payout_date": getdate(r.initiated_at or r.creation),
            "source_doctype": r.source_doctype, "source_name": r.source_name,
            "party": r.vendor_name or r.party, "amount": r.amount, "status_class": r.status_class,
            "utr": r.utr, "payment_entry": r.payment_entry,
            "bank_transaction": None, "bank_date": None, "bank_amount": None, "bank_status": None,
        }
        ba = erp_ba.get(r.open_bank_account)
        if r.status_class != "Paid":
            row["match"], row["match_key"] = _("n/a (not paid)"), "Unpaid"
        elif not ba:
            row["match"], row["match_key"] = _("Link an ERPNext Bank Account first"), "Unlinked"
        else:
            bt = find_by_ref(r.utr, ba) if r.utr else None
            if bt:
                used.add(bt.name)
                row["match"], row["match_key"] = _("Matched by UTR"), "Matched"
            else:
                cands = [c for c in find_by_amount(r.amount, ba, row["payout_date"]) if c.name not in used]
                if cands:
                    bt = cands[0]
                    used.add(bt.name)
                    row["match_key"] = "Possible"
                    row["match"] = _("Possible match (amount + date)") + (f" - {len(cands)} candidates" if len(cands) > 1 else "")
                else:
                    row["match"], row["match_key"] = _("Not in bank statement yet"), "Not found"
            if bt:
                row.update({"bank_transaction": bt.name, "bank_date": bt.date, "bank_amount": bt.withdrawal, "bank_status": bt.status})
        out.append(row)

    want = f.get("match_result")
    if want in ("Matched", "Possible", "Not found"):
        out = [x for x in out if x["match_key"] == want]
    return out


def find_by_ref(ref, bank_account):
    base = {"docstatus": 1, "bank_account": bank_account}
    return (frappe.db.get_value("Bank Transaction", {**base, "reference_number": ref}, BT_FIELDS, as_dict=True)
            or frappe.db.get_value("Bank Transaction", {**base, "transaction_id": ref}, BT_FIELDS, as_dict=True))


def find_by_amount(amount, bank_account, start):
    return frappe.get_all(
        "Bank Transaction",
        filters={"docstatus": 1, "bank_account": bank_account,
                 "withdrawal": ["between", [flt(amount) - 0.005, flt(amount) + 0.005]],
                 "date": ["between", [start, add_days(start, 7)]]},
        fields=BT_FIELDS, order_by="date asc", limit=5,
    )
