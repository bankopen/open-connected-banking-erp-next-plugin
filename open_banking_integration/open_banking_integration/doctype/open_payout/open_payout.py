import frappe
from frappe.model.document import Document

# Fields the app owns. They are read-only in the form, but "read only" is a UI
# hint that the REST API does not enforce, so they are also pinned here: a user
# who can write an Open Payout must not be able to post a status of their own
# choosing and have process_paid_lines() turn it into a Payment Entry.
SERVER_FIELDS = (
    "status", "environment", "merchant_transfer_batch_id",
    "initiated_by", "initiated_at", "submitted_by", "submitted_at",
    "last_checked_at", "error_message",
)
LINE_SERVER_FIELDS = (
    "status", "bank_status_code", "status_class", "bank_txn_ref_id",
    "merchant_txn_ref_id", "open_txn_id", "payment_entry", "error_message",
)


class OpenPayout(Document):
    def validate(self):
        from open_banking_integration.api.payouts import validate_draft

        before = self.get_doc_before_save()
        if before and before.status != "Draft" and not self.flags.open_internal:
            frappe.throw("Only Draft payouts can be edited.")
        if not self.flags.open_internal:
            self.pin_server_fields(before)
        if self.is_new():
            self.status = "Draft"
            self.environment = frappe.db.get_single_value("Open Settings", "environment")
        if self.status == "Draft":
            validate_draft(self)

    def pin_server_fields(self, before):
        """Restore every app-owned field to what is stored, so a save can only
        change what the user is actually allowed to change."""
        if self.is_new():
            for field in SERVER_FIELDS:
                self.set(field, None)
            for line in self.get("payout_lines") or []:
                for field in LINE_SERVER_FIELDS:
                    line.set(field, None)
            return

        # Normally supplied by the save cycle; read it back if it is missing so
        # an existing payout is never left unpinned.
        before = before or frappe.get_doc(self.doctype, self.name)
        for field in SERVER_FIELDS:
            self.set(field, before.get(field))
        stored = {line.name: line for line in before.get("payout_lines") or []}
        for line in self.get("payout_lines") or []:
            was = stored.get(line.name)
            for field in LINE_SERVER_FIELDS:
                line.set(field, was.get(field) if was else None)

    def on_trash(self):
        if self.status not in ("Draft", "Cancelled"):
            frappe.throw("Only Draft or Cancelled payouts can be deleted. Payout records are an audit trail.")
