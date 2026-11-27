frappe.ui.form.on("Open Statement Request", {
	refresh(frm) {
		if (frm.doc.status === "Pending" && frm.doc.mode === "Async") {
			frm.add_custom_button(__("Check Status"), () => {
				frappe.call({
					method: "open_banking_integration.api.statements.check_request",
					args: { name: frm.doc.name },
					freeze: true,
					callback() { frm.reload_doc(); },
				});
			});
		}
	},
});

frappe.ui.form.on("Open Statement Request", {
    refresh(frm) {
        if (frm.is_new()) return;
        frm.add_custom_button(__("View Bank Transactions"), async () => {
            const r = await frappe.db.get_value("Open Bank Account", frm.doc.open_bank_account, "erp_bank_account");
            const ba = r.message && r.message.erp_bank_account;
            if (!ba) {
                frappe.msgprint(__("Link an ERPNext Bank Account to this Open Bank Account first."));
                return;
            }
            frappe.route_options = { bank_account: ba, date: ["Between", [frm.doc.from_date, frm.doc.to_date]] };
            frappe.set_route("List", "Bank Transaction");
        });
        frm.add_custom_button(__("Fetch Again"), () => open_banking.fetch_statement({
            open_bank_account: frm.doc.open_bank_account, from_date: frm.doc.from_date, to_date: frm.doc.to_date,
            done: () => frm.reload_doc(),
        }));
    },
});

frappe.ui.form.on("Open Statement Request", {
    refresh(frm) {
        const grid = frm.get_field("statement_lines").grid;
        grid.cannot_add_rows = true;
        grid.cannot_delete_rows = true;
        grid.wrapper.find(".grid-add-row, .grid-remove-rows").hide();
        frm.set_df_property("statement_lines", "hidden", 0);
        frm.refresh_field("statement_lines");
    },
});

frappe.ui.form.on("Open Statement Request", {
    refresh(frm) {
        // the grid's own row-number column duplicates "Line No."
        frm.get_field("statement_lines").grid.wrapper
            .find(".row-index, .grid-heading-row .row-index").hide();
        frm.get_field("statement_lines").grid.wrapper
            .find(".grid-heading-row .col:first-child").hide();
    },
});

$(function () {
    if (!$("#open-stmt-style").length) {
        $('<style id="open-stmt-style">' +
          '[data-fieldname="statement_lines"] .row-index,' +
          '[data-fieldname="statement_lines"] .grid-heading-row .row-index{display:none!important}' +
          '[data-fieldname="column_break_1"] .section-head,' +
          '.form-column[data-fieldname="column_break_1"] .control-label{display:none}' +
          '</style>').appendTo("head");
    }
});

(function () {
    const API = "open_banking_integration.api.matching.";

    function show(r, frm) {
        const m = r.message || {};
        let msg = `Matched: ${m.matched || 0} &nbsp; Unmatched: ${m.unmatched || 0}`;
        if (m.matched_now !== undefined) msg = `Matched now: ${m.matched_now}<br>` + msg;
        if (m.removed !== undefined) msg = `Matches removed: ${m.removed}<br>` + msg;
        if ((m.errors || []).length) {
            msg += "<br><br>" + m.errors.map((e) => frappe.utils.escape_html(String(e))).join("<br>");
        }
        frappe.msgprint({ title: __("Matching"), message: msg, indicator: m.errors && m.errors.length ? "orange" : "green" });
        frm.reload_doc();
    }

    frappe.ui.form.on("Open Statement Request", {
        refresh(frm) {
            if (frm.is_new() || frm.doc.status !== "Completed") return;
            const rows = frm.doc.statement_lines || [];
            const matched = rows.filter(r => r.match_status === "Matched").length;
            frm.dashboard.set_headline(
                `${rows.length - matched} unmatched · ${matched} matched of ${rows.length} lines`);

            const call = (method, args) => frappe.call({
                method: API + method, args: Object.assign({ name: frm.doc.name }, args || {}),
                freeze: true, callback: r => show(r, frm),
            });
            const g = __("Matching");

            frm.add_custom_button(__("Match by UTR"), () => call("match_by_utr"), g);
            frm.add_custom_button(__("Match Manually"), async () => {
                const r = await frappe.db.get_value(
                    "Open Bank Account", frm.doc.open_bank_account, "erp_bank_account");
                frappe.route_options = {
                    bank_account: (r.message && r.message.erp_bank_account) || undefined,
                    bank_statement_from_date: frm.doc.from_date,
                    bank_statement_to_date: frm.doc.to_date,
                };
                frappe.set_route("Form", "Bank Reconciliation Tool");
            }, g);
            frm.add_custom_button(__("Remove Match"), () => {
                const sel = frm.get_field("statement_lines").grid.get_selected_children();
                if (!sel.length) return frappe.msgprint(__("Select the lines whose match you want to remove."));
                frappe.confirm(__("Remove the match on {0} selected line(s)?", [sel.length]),
                    () => call("remove_match", { line_nos: JSON.stringify(sel.map(r => r.line_no)) }));
            }, g);
            frm.add_custom_button(__("Refresh Statement"), () => call("refresh_statement"), g);
        },
    });
})();
