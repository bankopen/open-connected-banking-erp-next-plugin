import frappe

from open_banking_integration.api.bank_accounts import sync_bank_accounts


def sync_bank_accounts_job():
    """Daily. Does nothing unless Scheduled Sync is ticked in Open Settings."""
    if not frappe.db.get_single_value("Open Settings", "auto_sync_enabled"):
        return
    try:
        sync_bank_accounts()
    except Exception:
        frappe.log_error(title="Open scheduled bank account sync failed")


def refresh_balances_job():
    """Hourly. Does nothing unless Scheduled Sync is ticked in Open Settings."""
    if not frappe.db.get_single_value("Open Settings", "auto_sync_enabled"):
        return
    from open_banking_integration.api.balances import refresh_balances
    try:
        refresh_balances()
    except Exception:
        frappe.log_error(title="Open scheduled balance refresh failed")


def poll_pending_statements_job():
    """Every 10 minutes. Only touches requests that are still Pending."""
    from open_banking_integration.api.statements import poll_request
    for name in frappe.get_all("Open Statement Request",
                               filters={"status": "Pending", "mode": "Async"}, pluck="name"):
        try:
            poll_request(name)
        except Exception:
            frappe.log_error(title=f"Open statement poll failed: {name}")


STALE_CALL_MINUTES = 15


def poll_payouts_job():
    """Every 5 minutes. Only touches payouts that are in flight."""
    from frappe.utils import add_to_date, now_datetime

    names = frappe.get_all("Open Payout", pluck="name", filters={
        "status": ["in", ["Submitted", "Needs Review"]], "merchant_transfer_batch_id": ["is", "set"]})
    # Initiating / Submitting means a POST was in flight. If the worker died
    # mid-call nothing else ever moves the payout on, so re-check the ones that
    # have been sitting there long enough that no call can still be running.
    names += frappe.get_all("Open Payout", pluck="name", filters={
        "status": ["in", ["Initiating", "Submitting"]],
        "merchant_transfer_batch_id": ["is", "set"],
        "modified": ["<", add_to_date(now_datetime(), minutes=-STALE_CALL_MINUTES)]})
    if not names:
        return
    from open_banking_integration.api.payouts import refresh_status
    for name in names:
        try:
            refresh_status(name)
        except Exception:
            frappe.log_error(title=f"Open payout poll failed: {name}")


def purge_old_api_logs():
    """Delete Open API Log rows older than the retention days in Open Settings (0 = keep forever)."""
    import frappe
    from frappe.utils import add_days, cint, now_datetime
    days = cint(frappe.db.get_single_value("Open Settings", "log_retention_days"))
    if days <= 0:
        return
    frappe.db.delete("Open API Log", {"creation": ["<", add_days(now_datetime(), -days)]})
    frappe.db.commit()
