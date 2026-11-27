frappe.ui.form.on("Open Bank Account", {
    refresh(frm) {
        if (!frappe.boot.open_sandbox) { frm.set_df_property("is_sandbox", "hidden", 1); }
    },
});
