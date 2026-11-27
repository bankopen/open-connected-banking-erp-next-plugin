frappe.listview_settings["Open Bank Account"] = {
    onload(listview) {
        listview.page.add_inner_button(__("Sync Accounts"), () => {
            frappe.call({
                method: "open_banking_integration.api.bank_accounts.sync",
                freeze: true,
                freeze_message: __("Syncing accounts with Open..."),
                callback: (r) => {
                    const m = r.message || {};
                    const gone = cint(m.no_longer_in_open);
                    let html = `<table class="table table-bordered table-sm" style="margin-bottom:0">
                        <tr><td>${__("Accounts checked")}</td><td class="text-right"><b>${cint(m.total)}</b></td></tr>
                        <tr><td>${__("New accounts added")}</td><td class="text-right"><b>${cint(m.created)}</b></td></tr>
                        <tr><td>${__("Existing accounts updated")}</td><td class="text-right"><b>${cint(m.updated)}</b></td></tr>
                    </table>`;
                    if (gone) {
                        html += `<p class="text-muted small" style="margin-top:10px">` +
                            __("{0} account(s) are no longer returned by Open. Their records are kept and marked as not present in Open.", [gone]) + `</p>`;
                    }
                    frappe.msgprint({
                        title: __("Accounts Synced"),
                        message: html,
                        indicator: gone ? "orange" : "green",
                    });
                    listview.refresh();
                },
            });
        });

        listview.page.add_inner_button(__("Refresh Balances"), () => {
            frappe.call({
                method: "open_banking_integration.api.balances.refresh",
                freeze: true,
                freeze_message: __("Fetching the latest balances..."),
                callback: (r) => {
                    const m = r.message;
                    let n;
                    let errors = [];
                    if (m && typeof m === "object" && !Array.isArray(m)) {
                        n = m.refreshed !== undefined ? m.refreshed : (m.updated !== undefined ? m.updated : m.total);
                        errors = m.errors || [];
                        if (cint(m.not_in_erpnext)) {
                            errors = errors.concat([__("{0} account(s) returned by Open are not in ERPNext yet. Click Sync Accounts first, then refresh balances again.", [m.not_in_erpnext])]);
                        }
                    } else if (Array.isArray(m)) {
                        n = m.length;
                    }
                    frappe.show_alert({
                        message: n === 0 ? __("No balances were updated.") : (n !== undefined ? __("Balances refreshed for {0} account(s).", [n]) : __("Balances refreshed.")),
                        indicator: "green",
                    }, 6);
                    if (errors.length) {
                        frappe.msgprint({
                            title: __("Please Check"),
                            message: errors.map((e) => frappe.utils.escape_html(String(e))).join("<br>"),
                            indicator: "orange",
                        });
                    }
                    listview.refresh();
                },
            });
        });

        if (frappe.boot.open_sandbox) {
            listview.page.add_inner_button(__("Link Sandbox Account"), () => {
                frappe.prompt(
                    [{ fieldname: "partner_bank_id", fieldtype: "Int", label: __("Partner Bank ID"), reqd: 1, default: 1 }],
                    (v) => {
                        frappe.call({
                            method: "open_banking_integration.api.linking.start_linking",
                            args: { partner_bank_id: v.partner_bank_id },
                            freeze: true,
                            callback: (r) => {
                                const url = r.message && r.message.redirect_url;
                                if (!url) return;
                                window.open(url, "_blank");
                                frappe.msgprint({
                                    title: __("Complete the Linking"),
                                    message: __("A new tab has been opened to link the sandbox account. Finish the steps there, then click Sync Accounts.") +
                                        `<br><br><a href="${frappe.utils.escape_html(url)}" target="_blank">${__("Open the linking page again")}</a>`,
                                    indicator: "blue",
                                });
                            },
                        });
                    },
                    __("Link Sandbox Account")
                );
            });
        }
    },
};
