from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, now_datetime

from open_banking_integration.api.client import OpenBankingClient
from open_banking_integration.utils import bank_label, display_name, to_amount

DOCTYPE = "Open Bank Account"
LIST_PATH = "/v1/connected_banking/bank_accounts"


def _parse_dt(value):
    if not value:
        return None
    try:
        dt = get_datetime(value)
    except Exception:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
    return dt


def _values(acc):
    return {
        "account_name": display_name(acc),
        "account_number_masked": (acc.get("account_number") or "").strip(),
        "ifsc": (acc.get("ifsc") or "").strip().upper(),
        "bank_label": bank_label(acc),
        "partner_bank_id": acc.get("partner_bank_id"),
        "identifier": (acc.get("identifier") or "").strip(),
        "status": acc.get("status"),
        "is_sandbox": 1 if acc.get("is_sandbox") else 0,
        "redirect_url": acc.get("redirect_url") or "",
        "balance": to_amount(acc.get("balance")),
        "balance_refreshed_at": _parse_dt(acc.get("balance_refreshed_at")),
        "is_active_in_open": 1,
    }


def sync_bank_accounts():
    """Full refresh. Upserts by Open's bank_account_id. Never deletes: accounts
    Open no longer returns are only flagged, because other records may refer
    to them. The flagging step is reached only if every page was fetched."""
    client = OpenBankingClient()
    now = now_datetime()
    seen, created, updated = set(), 0, 0

    for acc in client.paginate(LIST_PATH, "bank_accounts", limit=100):
        acc_id = acc.get("bank_account_id")
        if not acc_id:
            continue
        seen.add(acc_id)
        values = {**_values(acc), "last_synced_at": now}
        if frappe.db.exists(DOCTYPE, acc_id):
            doc = frappe.get_doc(DOCTYPE, acc_id)
            doc.update(values)
            doc.save(ignore_permissions=True)
            updated += 1
        else:
            frappe.get_doc(
                {"doctype": DOCTYPE, "open_bank_account_id": acc_id, **values}
            ).insert(ignore_permissions=True)
            created += 1

    flagged = 0
    for name in frappe.get_all(DOCTYPE, filters={"is_active_in_open": 1}, pluck="name"):
        if name not in seen:
            frappe.db.set_value(DOCTYPE, name, "is_active_in_open", 0)
            flagged += 1

    frappe.db.commit()
    return {"total": len(seen), "created": created, "updated": updated, "no_longer_in_open": flagged}


@frappe.whitelist()
def sync():
    frappe.only_for(("System Manager", "Accounts Manager"))
    return sync_bank_accounts()
