import frappe

from open_banking_integration.api.client import OpenBankingClient
from open_banking_integration.utils import sandbox_enabled


@frappe.whitelist()
def start_linking(partner_bank_id):
    """Sandbox only. Returns a one-time Open page where test account details
    are entered. partner_bank_id MUST be an integer: Open rejects a string
    (OPN_CB_AL_001) even though its docs example shows one."""
    if not sandbox_enabled():
        frappe.throw("Sandbox account linking is not available on this site.")
    frappe.only_for(("System Manager", "Accounts Manager"))
    if frappe.db.get_single_value("Open Settings", "environment") != "Sandbox":
        frappe.throw("Linking from here is sandbox-only. Production accounts are linked through Open.")
    try:
        pid = int(partner_bank_id)
    except (TypeError, ValueError):
        frappe.throw("Partner Bank ID must be a number.")
    client = OpenBankingClient()
    body = client.parse(client.post("/v1/connected_banking/linking/initiate", {"partner_bank_id": pid}))
    return {"redirect_url": (body.get("data") or {}).get("redirect_url")}
