frappe.query_reports["Prisoner Inventory"] = {
	filters: [
		{ fieldname: "camp", label: __("Camp"), fieldtype: "Link", options: "Camp", reqd: 1 },
	],
	onload(report) {
		frappe
			.call("jail.jail.report.prisoner_inventory.prisoner_inventory.get_default_camp")
			.then(({ message }) => {
				const filter = report.get_filter("camp");
				if (message.locked) {
					// An instructor may have no read access to Camp, so show the name as plain text.
					filter.df.fieldtype = "Data";
					filter.df.read_only = 1;
					filter.refresh();
				}
				if (message.camp) report.set_filter_value("camp", message.camp);
			});
	},
	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "prisoner_type") value = __(value);
		return default_formatter(value, row, column, data);
	},
};
