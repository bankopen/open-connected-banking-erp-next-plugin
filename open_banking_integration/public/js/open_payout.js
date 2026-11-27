const OBI_PAYOUT_API = "open_banking_integration.api.payouts.";
const OBI_TERMINAL = ["Draft", "Cancelled", "Completed", "Failed", "Partially Completed"];
const OBI_COLORS = {
	"Draft": "gray", "Initiating": "orange", "Awaiting OTP": "orange", "Submitting": "orange",
	"Submitted": "blue", "Completed": "green", "Partially Completed": "yellow",
	"Failed": "red", "Needs Review": "red", "Cancelled": "gray",
};

frappe.ui.form.on("Open Payout", {
	refresh(frm) {
		const s = frm.doc.status;
		if (frm.is_new()) return;
		frm.page.set_indicator(__(s), OBI_COLORS[s] || "gray");
		frm.set_df_property("payout_lines", "read_only", s === "Draft" ? 0 : 1);

		const run = (method, args) =>
			frappe.call({
				method: OBI_PAYOUT_API + method,
				args,
				freeze: true,
				freeze_message: __("Working..."),
				callback(r) {
					const m = r.message || {};
					if (m.ok === false) {
						frappe.msgprint({ title: __("Not completed"), message: frappe.utils.escape_html(m.message || ""), indicator: "red" });
					} else if (m.message) {
						frappe.show_alert({ message: frappe.utils.escape_html(m.message), indicator: "green" });
					}
					frm.reload_doc();
				},
			});

		if (s === "Draft" && !frm.is_dirty()) {
			frm.add_custom_button(__("Initiate with Open"), () => {
				const prod = frm.doc.environment === "Production";
				frappe.confirm(
					__("Send {0} payout line(s) totalling {1} to Open ({2})? An OTP is then sent for approval.", [
						frm.doc.payout_lines.length,
						format_currency(frm.doc.total_amount),
						prod ? "<b>PRODUCTION: real money</b>" : "Sandbox",
					]),
					() => run("initiate", { name: frm.doc.name })
				);
			}).addClass("btn-primary");
		}

		if (s === "Awaiting OTP") {
			frm.add_custom_button(__("Enter OTP & Submit"), () => {
				const icici = cint(frm.doc.partner_bank_id) === 1;
				const lei = icici && flt(frm.doc.total_amount) >= 500000000;
				frappe.prompt(
					[
						{ fieldname: "otp", fieldtype: "Data", label: __("OTP"), reqd: 1 },
						{ fieldname: "transaction_token", fieldtype: "Data", label: __("Transaction Token (ICICI)"), reqd: icici ? 1 : 0, hidden: icici ? 0 : 1 },
						{ fieldname: "bene_lei", fieldtype: "Data", label: __("Beneficiary LEI (20 characters)"), reqd: lei ? 1 : 0, hidden: lei ? 0 : 1 },
					],
					(v) => run("submit_otp", { name: frm.doc.name, otp: v.otp, transaction_token: v.transaction_token, bene_lei: v.bene_lei }),
					__("Approve and Submit"),
					__("Submit")
				);
			}).addClass("btn-primary");
		}

		if (["Draft", "Awaiting OTP"].includes(s)) {
			frm.add_custom_button(__("Cancel Payout"), () =>
				frappe.confirm(__("Cancel this payout? Open has no cancel call, so an initiated batch's OTP simply lapses."),
					() => run("cancel_payout", { name: frm.doc.name })), __("Actions"));
		}

		if (!OBI_TERMINAL.includes(s)) {
			frm.add_custom_button(__("Check Status"), () => run("check_status", { name: frm.doc.name }));
		}

		const unpaid = (frm.doc.payout_lines || []).filter((l) => l.status_class === "Paid" && !l.payment_entry);
		if (unpaid.length && ["Submitted", "Completed", "Partially Completed", "Needs Review"].includes(s)) {
			frm.add_custom_button(__("Create Payment Entries"), () => run("create_payment_entries", { name: frm.doc.name }), __("Actions"));
			const noRef = unpaid.filter((l) => !l.bank_txn_ref_id);
			if (noRef.length) {
				frm.add_custom_button(__("Create Payment Entries (no bank reference)"), () =>
					frappe.confirm(__("The bank returned no reference for {0} line(s). Create the Payment Entries anyway?", [noRef.length]),
						() => run("create_payment_entries", { name: frm.doc.name, allow_missing_reference: 1 })), __("Actions"));
			}
		}
	},
});

frappe.ui.form.on("Open Payout Line", {
	source_name(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.source_doctype || !row.source_name) return;
		frappe.call({
			method: OBI_PAYOUT_API + "get_source_info",
			args: { doctype: row.source_doctype, name: row.source_name },
			callback(r) {
				const m = r.message || {};
				const values = {};
				["party_type", "party", "vendor_name", "bank_account_number", "ifsc"].forEach((k) => { if (m[k]) values[k] = m[k]; });
				if (m.outstanding !== null && m.outstanding !== undefined) values.amount = m.outstanding;
				frappe.model.set_value(cdt, cdn, values);
			},
		});
	},
});

frappe.ui.form.on("Open Payout", {
    refresh(frm) {
        const grid = frm.fields_dict.payout_lines && frm.fields_dict.payout_lines.grid;
        if (grid && !frappe.boot.open_sandbox) {
            grid.update_docfield_property("test_prefix", "hidden", 1);
            grid.update_docfield_property("test_prefix", "in_list_view", 0);
            grid.reset_grid();
        }
    },
});

frappe.ui.form.on("Open Payout", {
    refresh(frm) {
        if (!frappe.boot.open_sandbox) {
            frm.set_df_property("environment", "hidden", 1);
        }
    },
});

frappe.ui.form.on("Open Payout", {
    refresh(frm) {
        const grid = frm.fields_dict.payout_lines && frm.fields_dict.payout_lines.grid;
        if (grid && !frappe.boot.open_hrms) {
            grid.update_docfield_property("source_doctype", "options", "Purchase Invoice\nJournal Entry");
            grid.reset_grid();
        }
    },
});

// ---- Submit with OTP dialog + Transfer Result dialog -------------------------
function obiEsc(v) { return frappe.utils.escape_html(v == null ? "" : String(v)); }

function obiOtpDialog(frm) {
    const me = frappe.session.user;
    if (me !== "Administrator" && me === frm.doc.initiated_by) {
        return frappe.msgprint({ title: __("Not allowed"), indicator: "red",
            message: __("The person who initiated a payout cannot approve it. Ask another approver.") });
    }
    const icici = cint(frm.doc.partner_bank_id) === 1;
    const lei = icici && flt(frm.doc.total_amount) >= 500000000;
    const lines = (frm.doc.payout_lines || []).map((l, i) =>
        `<tr><td>${i + 1}</td><td>${obiEsc(l.vendor_name)}</td>
         <td>${obiEsc((l.bank_account_number || "").slice(-4).padStart(4, "•"))}</td>
         <td>${obiEsc(l.ifsc)}</td><td class="text-right">${format_currency(l.amount)}</td></tr>`).join("");
    const d = new frappe.ui.Dialog({
        title: __("Approve and Submit"),
        fields: [
            { fieldtype: "HTML", fieldname: "summary" },
            { fieldname: "otp", fieldtype: "Data", label: __("OTP"), reqd: 1 },
            { fieldname: "transaction_token", fieldtype: "Data", label: __("Transaction Token (ICICI)"), reqd: icici ? 1 : 0, hidden: icici ? 0 : 1 },
            { fieldname: "bene_lei", fieldtype: "Data", label: __("Beneficiary LEI (20 characters)"), reqd: lei ? 1 : 0, hidden: lei ? 0 : 1 },
        ],
        primary_action_label: __("Submit"),
        primary_action(v) {
            frappe.call({
                method: OBI_PAYOUT_API + "submit_otp",
                args: { name: frm.doc.name, otp: v.otp, transaction_token: v.transaction_token, bene_lei: v.bene_lei },
                freeze: true, freeze_message: __("Submitting to the bank..."),
                callback(r) {
                    const m = r.message || {};
                    d.hide();
                    if (m.ok === false) {
                        frappe.msgprint({ title: __("Not completed"), message: obiEsc(m.message || ""), indicator: "red" });
                    } else {
                        obiResultDialog(m);
                    }
                    frm.reload_doc();
                },
            });
        },
    });
    d.fields_dict.summary.$wrapper.html(
        `<table class="table table-bordered table-sm">
           <thead><tr><th>#</th><th>${__("Beneficiary")}</th><th>${__("A/c")}</th><th>IFSC</th>
           <th class="text-right">${__("Amount")}</th></tr></thead><tbody>${lines}</tbody>
           <tfoot><tr><td colspan="4"><b>${__("Total")} (${(frm.doc.payout_lines || []).length})</b></td>
           <td class="text-right"><b>${format_currency(frm.doc.total_amount)}</b></td></tr></tfoot></table>`);
    d.show();
}

frappe.ui.form.on("Open Payout", {
    refresh(frm) {
        if (frm.is_new()) return;
        const s = frm.doc.status;
        if (s === "Awaiting OTP") {
            frm.remove_custom_button(__("Enter OTP & Submit"));
            frm.add_custom_button(__("Enter OTP & Submit"), () => obiOtpDialog(frm)).addClass("btn-primary");
        }
        if (!OBI_TERMINAL.includes(s)) {
            frm.remove_custom_button(__("Check Status"));
            frm.add_custom_button(__("Refresh Status"), () =>
                frappe.call({
                    method: OBI_PAYOUT_API + "check_status", args: { name: frm.doc.name },
                    freeze: true, freeze_message: __("Asking the bank..."),
                    callback(r) {
                        const m = r.message || {};
                        if (m.ok === false) {
                            frappe.msgprint({ title: __("Not completed"), message: obiEsc(m.message || ""), indicator: "red" });
                        } else if (m.lines && m.lines.length) {
                            obiResultDialog(m);
                        }
                        frm.reload_doc();
                    },
                }));
        }
    },
});


frappe.ui.form.on("Open Payout", {
    setup(frm) {
        frm.set_query("open_bank_account", () => ({ filters: { status: "active" } }));
    },
});

function obiResultDialog(m) {
    const labels = { Paid: [__("Paid"), "green"], Failed: [__("Failed"), "red"] };
    const rows = (m.lines || []).map((l, i) => {
        const s = labels[l.status] || [__("In progress"), "orange"];
        return `<tr><td>${i + 1}</td><td>${obiEsc(l.vendor_name)}</td>
            <td class="text-right">${format_currency(l.amount)}</td>
            <td><span class="indicator-pill ${s[1]}">${s[0]}</span></td>
            <td>${obiEsc(l.utr)}</td></tr>`;
    }).join("");
    const pe = ((m.message || "").match(/Payment Entries created: (\d+)/) || [])[1] || 0;
    const d = new frappe.ui.Dialog({
        title: __("Transfer Result"),
        fields: [{ fieldtype: "HTML", fieldname: "res" }],
        primary_action_label: __("Close"),
        primary_action() { d.hide(); },
    });
    d.fields_dict.res.$wrapper.html(
        `<table class="table table-bordered table-sm">
           <thead><tr><th>#</th><th>${__("Beneficiary")}</th><th class="text-right">${__("Amount")}</th>
           <th>${__("Result")}</th><th>${__("Bank Reference (UTR)")}</th></tr></thead>
           <tbody>${rows}</tbody></table>` +
        (cint(pe) ? `<p class="text-muted small">${__("{0} Payment Entry created automatically.", [pe])}</p>` : ""));
    d.show();
}

// ---- Pay Bills ---------------------------------------------------------------
function obiBillsDialog(frm) {
    const used = new Set((frm.doc.bills || []).map((b) => b.reference_name));
    (frm.doc.payout_lines || []).forEach((l) => {
        if (l.source_doctype === "Purchase Invoice" && l.source_name) used.add(l.source_name);
    });

    const selected = () => d.fields_dict.bills.grid.get_selected_children();
    const updateTotal = () => {
        const sel = selected();
        const t = sel.reduce((a, r) => a + flt(r.allocate), 0);
        d.fields_dict.total.$wrapper.html(
            `<p><b>${__("Total to pay")}:</b> ${format_currency(t)} &nbsp; <span class="text-muted">(${__("{0} bill(s) selected", [sel.length])})</span></p>`);
    };
    const load = () => {
        const supplier = d.get_value("supplier");
        if (!supplier) return;
        frappe.call({
            method: OBI_PAYOUT_API + "get_outstanding_bills",
            args: { supplier, payout: frm.is_new() ? null : frm.doc.name },
            callback(r) {
                const m = r.message || {};
                const rows = (m.bills || []).filter((b) => !used.has(b.name)).map((b) => ({
                    reference_name: b.name, bill_no: b.bill_no, due_date: b.due_date,
                    outstanding: b.outstanding, available: b.available, allocate: b.available,
                }));
                d.fields_dict.bills.df.data = rows;
                d.fields_dict.bills.grid.refresh();
                let note = rows.length ? "" : `<p class="text-muted">${__("This supplier has no outstanding bills available to pay.")}</p>`;
                if (flt(m.unallocated_advance) > 0) {
                    note += `<p class="text-warning">${__("This supplier has {0} in unallocated advances. Consider settling them first.", [format_currency(m.unallocated_advance)])}</p>`;
                }
                d.fields_dict.warn.$wrapper.html(note);
                updateTotal();
            },
        });
    };

    const d = new frappe.ui.Dialog({
        title: __("Pay Bills"),
        size: "extra-large",
        fields: [
            { fieldname: "supplier", fieldtype: "Link", options: "Supplier", label: __("Supplier"), reqd: 1, onchange: load },
            { fieldname: "warn", fieldtype: "HTML" },
            {
                fieldname: "bills", fieldtype: "Table", label: __("Outstanding Bills"),
                cannot_add_rows: 1, cannot_delete_rows: 1, in_place_edit: 1, data: [],
                fields: [
                    { fieldname: "reference_name", fieldtype: "Data", label: __("Bill"), read_only: 1, in_list_view: 1, columns: 2 },
                    { fieldname: "bill_no", fieldtype: "Data", label: __("Supplier Invoice No"), read_only: 1, in_list_view: 1, columns: 2 },
                    { fieldname: "due_date", fieldtype: "Date", label: __("Due Date"), read_only: 1, in_list_view: 1, columns: 2 },
                    { fieldname: "outstanding", fieldtype: "Currency", label: __("Outstanding"), read_only: 1 },
                    { fieldname: "available", fieldtype: "Currency", label: __("Outstanding"), read_only: 1, in_list_view: 1, columns: 2 },
                    { fieldname: "allocate", fieldtype: "Currency", label: __("Pay Now"), in_list_view: 1, columns: 2 },
                ],
            },
            { fieldname: "total", fieldtype: "HTML" },
        ],
        primary_action_label: __("Add to Payout"),
        primary_action() {
            const sel = selected();
            if (!sel.length) return frappe.msgprint(__("Tick at least one bill."));
            for (const r of sel) {
                if (flt(r.allocate) <= 0) return frappe.msgprint(__("Enter an amount for {0}.", [r.reference_name]));
                if (flt(r.allocate) > flt(r.available) + 0.005) {
                    return frappe.msgprint(__("{0}: the amount is more than the {1} available.", [r.reference_name, format_currency(r.available)]));
                }
            }
            const supplier = d.get_value("supplier");
            frappe.call({
                method: OBI_PAYOUT_API + "get_party_bank_details",
                args: { party_type: "Supplier", party: supplier },
                callback(r2) {
                    const bank = r2.message || {};
                    const group = frappe.utils.get_random(10);
                    const total = sel.reduce((a, r) => a + flt(r.allocate), 0);
                    const names = sel.map((r) => r.bill_no || r.reference_name);
                    (frm.doc.payout_lines || [])
                        .filter((l) => !l.source_name && !l.is_bill_payment && !flt(l.amount))
                        .forEach((l) => frappe.model.clear_doc(l.doctype, l.name));
                    frm.add_child("payout_lines", {
                        source_doctype: "Purchase Invoice", is_bill_payment: 1, bill_group: group,
                        party_type: "Supplier", party: supplier,
                        vendor_name: bank.vendor_name, bank_account_number: bank.bank_account_number, ifsc: bank.ifsc,
                        amount: total, bill_summary: __("{0} bill(s): {1}", [sel.length, names.join(", ")]),
                        remarks: ("Bills " + names.join(" ")).replace(/[^A-Za-z0-9 \-\/]/g, "").slice(0, 40),
                    });
                    sel.forEach((r) => frm.add_child("bills", {
                        bill_group: group, reference_doctype: "Purchase Invoice", reference_name: r.reference_name,
                        bill_no: r.bill_no, due_date: r.due_date, outstanding: r.outstanding, allocated_amount: flt(r.allocate),
                    }));
                    (frm.doc.payout_lines || []).forEach((l, i) => { l.idx = i + 1; });
                    frm.refresh_field("payout_lines");
                    frm.refresh_field("bills");
                    frm.dirty();
                    d.hide();
                    if (!bank.bank_account_number || !bank.ifsc) {
                        frappe.msgprint({ indicator: "orange", title: __("Bank details missing"),
                            message: __("This supplier has no bank account with account number and IFSC in ERPNext. Add them on the supplier's Bank Account, or fill them in on the payout line, before initiating.") });
                    }
                },
            });
        },
    });
    d.$wrapper.on("click change keyup", ".grid-row-check, input", () => setTimeout(updateTotal, 60));
    d.show();
}

frappe.ui.form.on("Open Payout", {
    refresh(frm) {
        if (frm.is_new() || frm.doc.status === "Draft") {
            frm.add_custom_button(__("Pay Bills"), () => obiBillsDialog(frm));
        }
    },
});
