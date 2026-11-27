import frappe
from frappe.utils import now_datetime


@frappe.whitelist()
def test_connection():
    """GET /bank_accounts?limit=1 and record the result on the settings page."""
    frappe.only_for("System Manager")
    from open_banking_integration.api.client import OpenBankingClient, OpenBankingError

    try:
        client = OpenBankingClient()
        client.parse(client.get("/v1/connected_banking/bank_accounts", {"limit": 1}))
        result, ok = "Success", True
    except OpenBankingError as exc:
        result, ok = f"Failed: {exc.code or exc.http_status or ''} {exc}".strip(), False
    except frappe.ValidationError as exc:
        result, ok = f"Failed: {exc}", False

    frappe.db.set_single_value("Open Settings", "last_connection_status", result[:140])
    frappe.db.set_single_value("Open Settings", "last_connection_test", now_datetime())
    return {"ok": ok, "message": result}
