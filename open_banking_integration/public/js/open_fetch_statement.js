window.open_banking = window.open_banking || {};

open_banking.fetch_statement = function (opts) {
    opts = opts || {};
    const today = frappe.datetime.get_today();

    function describe(m) {
        if (m.queued) {
            return __("Your date range is long, so the statement is being fetched in {0} parts in the background. Open Statement Requests in a minute to see the result.", [m.windows]);
        }
        return (m.results || []).map((r) => {
            const range = "<b>" + frappe.datetime.str_to_user(r.from_date) + " - " + frappe.datetime.str_to_user(r.to_date) + "</b>: ";
            if (r.status === "Completed") {
                return range + __("{0} new transaction(s) added, {1} already in ERPNext.", [r.lines_imported, r.lines_skipped]) +
                    (r.lines_failed ? " " + __("{0} could not be imported.", [r.lines_failed]) : "");
            }
            if (r.status === "Pending") {
                return range + __("The bank is still preparing this statement. Use Retry Pending on the Statement Requests list in a few minutes.");
            }
            return range + __("The statement could not be fetched.") + (r.error_message ? " " + frappe.utils.escape_html(r.error_message) : "");
        }).join("<br>");
    }

    const d = new frappe.ui.Dialog({
        title: __("Fetch Statement"),
        fields: [
            { fieldname: "open_bank_account", fieldtype: "Link", options: "Open Bank Account", label: __("Bank Account"), reqd: 1,
              default: opts.open_bank_account || opts.bank_account || opts.account || "",
              get_query: () => ({ filters: { status: "active" } }) },
            { fieldname: "from_date", fieldtype: "Date", label: __("From Date"), reqd: 1,
              default: opts.from_date || frappe.datetime.add_days(today, -7) },
            { fieldname: "to_date", fieldtype: "Date", label: __("To Date"), reqd: 1, default: opts.to_date || today },
        ],
        primary_action_label: __("Fetch"),
        primary_action(v) {
            d.hide();
            frappe.call({
                method: "open_banking_integration.api.statements.fetch_statement",
                args: { open_bank_account: v.open_bank_account, from_date: v.from_date, to_date: v.to_date },
                freeze: true, freeze_message: __("Fetching the statement from the bank..."),
                callback(r) {
                    const m = r.message || {};
                    const ok = m.queued || (m.results || []).every((x) => x.status === "Completed");
                    frappe.msgprint({ title: __("Statement"), message: describe(m), indicator: ok ? "green" : "orange" });
                    if (opts.done) opts.done(m);
                },
            });
        },
    });
    d.show();
};
