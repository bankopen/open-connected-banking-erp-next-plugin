import frappe
from frappe.utils import now_datetime

from open_banking_integration.api.client import OpenBankingClient
from open_banking_integration.utils import to_amount

DOCTYPE = "Open Bank Account"
BALANCE_PATH = "/v1/connected_banking/balance"


def refresh_balances(bank_account_id=None):
    """One call returns balances for all accounts. The response has no
    timestamp, so the fetch time is stored as balance_refreshed_at."""
    client = OpenBankingClient()
    params = {"bank_account_id": bank_account_id} if bank_account_id else None
    now = now_datetime()
    updated = unknown = 0
    for row in client.paginate(BALANCE_PATH, "balances", limit=100, extra_params=params):
        acc_id = row.get("bank_account_id")
        if not acc_id or not frappe.db.exists(DOCTYPE, acc_id):
            unknown += 1
            continue
        frappe.db.set_value(
            DOCTYPE, acc_id,
            {"balance": to_amount(row.get("balance")), "balance_refreshed_at": now},
        )
        updated += 1
    frappe.db.commit()
    return {"updated": updated, "not_in_erpnext": unknown}


@frappe.whitelist()
def refresh(bank_account_id=None):
    frappe.only_for(("System Manager", "Accounts Manager"))
    return refresh_balances(bank_account_id)
