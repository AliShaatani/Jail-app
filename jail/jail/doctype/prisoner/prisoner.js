frappe.ui.form.on("Prisoner", {
	refresh(frm) {
		if (frm.is_new() || !frappe.user.has_role(["Jail Manager", "System Manager"])) return;
		const in_custody = frm.doc.custody_status === "In Custody";
		frm.add_custom_button(in_custody ? __("Exit") : __("Entry"), () => {
			frappe.route_options = { action: in_custody ? "Exit" : "Entry", prisoner: frm.doc.name };
			frappe.set_route("prisoner-movement");
		});
	},
	soldier(frm) {
		if (!frm.doc.soldier) return;
		frappe
			.call("jail.jail.doctype.prisoner.prisoner.get_soldier_details", { soldier: frm.doc.soldier })
			.then(({ message }) => frm.set_value(message));
	},
	prisoner_type(frm) {
		if (frm.doc.prisoner_type !== "Military" && frm.doc.soldier) frm.set_value("soldier", null);
	},
});
