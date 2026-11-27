frappe.listview_settings["Open Payout"] = {
    add_fields: ["status"],
    get_indicator(doc) {
        const colors = {
            "Draft": "gray", "Initiating": "orange", "Awaiting OTP": "yellow", "Submitting": "orange",
            "Submitted": "blue", "Completed": "green", "Partially Completed": "orange",
            "Failed": "red", "Needs Review": "red", "Cancelled": "gray",
        };
        return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
    },
};

(function () {
    const prev = frappe.listview_settings["Open Payout"].onload;
    frappe.listview_settings["Open Payout"].onload = function (listview) {
        if (prev) prev(listview);
        const go = (names) => {
            if (!names.length) return frappe.show_alert({ message: __("Nothing to refresh"), indicator: "orange" });
            frappe.call({
                method: "open_banking_integration.api.payouts.refresh_many",
                args: { names: JSON.stringify(names) }, freeze: true,
                callback(r) {
                    const m = r.message || {};
                    frappe.show_alert({ message: __("Refreshed {0} payout(s)", [m.refreshed || 0]),
                        indicator: (m.errors || []).length ? "orange" : "green" });
                    if ((m.errors || []).length) {
                        frappe.msgprint(m.errors.map((e) => frappe.utils.escape_html(String(e))).join("<br>"));
                    }
                    listview.refresh();
                },
            });
        };
        listview.page.add_inner_button(__("Refresh Status"), () => {
            const sel = listview.get_checked_items(true);
            if (sel.length) return go(sel);
            frappe.db.get_list("Open Payout", {
                fields: ["name"], limit: 200,
                filters: { status: ["in", ["Initiating", "Awaiting OTP", "Submitting", "Submitted", "Needs Review"]] },
            }).then(rows => go(rows.map(r => r.name)));
        });
    };
})();
