frappe.query_reports["Open Payout Reconciliation"] = {
	filters: [
		{
			fieldname: "open_bank_account",
			label: __("Bank Account"),
			fieldtype: "Link",
			options: "Open Bank Account",
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "status_class",
			label: __("Payout Status"),
			fieldtype: "Select",
			options: ["", "Paid", "In Progress", "Failed", "Action Needed", "Review", "Cancelled"],
		},
		{
			fieldname: "match_result",
			label: __("Match Result"),
			fieldtype: "Select",
			options: ["", "Matched", "Possible", "Not found"],
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "match" && data && data.match) {
			const m = data.match;
			const color = m.startsWith("Matched")
				? "green"
				: m.startsWith("Possible")
				? "orange"
				: m.startsWith("Not in bank")
				? "red"
				: "gray";
			value = `<span style="color:var(--${color}-600, ${color})">${value}</span>`;
		}
		return value;
	},
};
