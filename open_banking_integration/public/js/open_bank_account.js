frappe.ui.form.on("Open Bank Account", {
	refresh(frm) {
		if (frm.doc.redirect_url && frm.doc.status === "initiated") {
			frm.add_custom_button(__("Complete Account Linking"), () => {
				if (!/^https:\/\/([a-z0-9-]+\.)*open\.money\//.test(frm.doc.redirect_url)) {
					frappe.throw(__("Unexpected linking URL. Not opening it."));
				}
				window.open(frm.doc.redirect_url, "_blank", "noopener");
			});
		}
		if (frm.is_new()) return;

		frm.add_custom_button(
			__("Refresh Balance"),
			() => {
				frappe.call({
					method: "open_banking_integration.api.balances.refresh",
					args: { bank_account_id: frm.doc.name },
					freeze: true,
					freeze_message: __("Fetching balance..."),
					callback() {
						frm.reload_doc();
					},
				});
			},
			__("Actions")
		);

		frm.add_custom_button(
			__("Fetch Statement"),
			() => {
				frappe.prompt(
					[
						{
							fieldname: "from_date",
							fieldtype: "Date",
							label: __("From Date"),
							reqd: 1,
							default: frappe.datetime.add_days(frappe.datetime.get_today(), -7),
						},
						{
							fieldname: "to_date",
							fieldtype: "Date",
							label: __("To Date"),
							reqd: 1,
							default: frappe.datetime.get_today(),
						},
					],
					(v) => {
						frappe.call({
							method: "open_banking_integration.api.statements.fetch_statement",
							args: {
								open_bank_account: frm.doc.name,
								from_date: v.from_date,
								to_date: v.to_date,
							},
							freeze: true,
							freeze_message: __("Fetching statement..."),
							callback(r) {
								const m = r.message || {};
								if (m.queued) {
									frappe.msgprint(
										__("{0} windows queued. Watch Open Statement Request.", [
											m.windows,
										])
									);
								} else {
									frappe.set_route("List", "Open Statement Request");
								}
							},
						});
					},
					__("Fetch Statement"),
					__("Fetch")
				);
			},
			__("Actions")
		);
	},
});
