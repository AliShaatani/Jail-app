frappe.ui.form.on("Prisoner Custody", {
	setup(frm) {
		frm.set_query("room", () => ({ filters: { camp: frm.doc.camp } }));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		const ongoing = frm.doc.status === "Ongoing";
		frm.page.set_indicator(__(frm.doc.status), ongoing ? "orange" : "green");
	},
});
