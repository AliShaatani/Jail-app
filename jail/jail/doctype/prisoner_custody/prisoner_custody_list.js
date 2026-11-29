frappe.listview_settings["Prisoner Custody"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return [__(doc.status), doc.status === "Ongoing" ? "orange" : "green", `status,=,${doc.status}`];
	},
};
