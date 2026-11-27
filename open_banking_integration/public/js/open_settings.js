frappe.ui.form.on("Open Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Test Connection"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the settings first."));
				return;
			}
			frappe.call({
				method: "open_banking_integration.api.settings.test_connection",
				freeze: true,
				freeze_message: __("Calling Open..."),
				callback(r) {
					const res = r.message || {};
					frappe.msgprint({
						title: res.ok ? __("Connected") : __("Connection failed"),
						message: frappe.utils.escape_html(res.message || ""),
						indicator: res.ok ? "green" : "red",
					});
					frm.reload_doc();
				},
			});
		});
		frm.add_custom_button(__("View API Audit Log"), () => frappe.set_route("List", "Open API Log"));
	},
});

frappe.ui.form.on("Open Settings", {
    refresh(frm) {
        if (!frappe.boot.open_sandbox) {
            frm.set_df_property("environment", "hidden", 1);
        }
    },
});
