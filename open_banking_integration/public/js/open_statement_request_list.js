frappe.listview_settings["Open Statement Request"] = {
    add_fields: ["status"],
    get_indicator(doc) {
        const c = { Pending: "orange", Completed: "green", Failed: "red" };
        return [__(doc.status), c[doc.status] || "gray", "status,=," + doc.status];
    },
    onload(listview) {
        listview.page.add_inner_button(__("Fetch Statement"), () => open_banking.fetch_statement({ done: () => listview.refresh() }));
        listview.page.add_inner_button(__("Retry Pending"), () => {
            frappe.call({
                method: "open_banking_integration.api.statements.retry_pending", freeze: true,
                callback(r) {
                    const m = r.message || {};
                    frappe.show_alert({ message: __("Checked {0} pending request(s)", [m.checked || 0]), indicator: (m.errors || []).length ? "orange" : "green" });
                    listview.refresh();
                },
            });
        });
    },
};
