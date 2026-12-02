frappe.query_reports["Prisoner Inventory"] = {
	filters: [
		{ fieldname: "camp", label: __("Camp"), fieldtype: "Select", options: [""], reqd: 1 },
	],
	onload(report) {
		// Guards may not read Camp, so the choices come from the report itself.
		frappe.call("jail.jail.report.prisoner_inventory.prisoner_inventory.get_camps").then(({ message }) => {
			const filter = report.get_filter("camp");
			filter.df.options = ["", ...message];
			filter.refresh();
			if (message.length === 1) report.set_filter_value("camp", message[0]);
		});
	},
	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "prisoner_type") value = __(value);
		return default_formatter(value, row, column, data);
	},
};
