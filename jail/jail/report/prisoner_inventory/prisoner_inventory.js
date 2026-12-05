frappe.query_reports["Prisoner Inventory"] = {
	filters: [
		{ fieldname: "camp", label: __("Camp"), fieldtype: "Select", options: [""] },
	],
	onload(report) {
		// Guards may not read Camp, so the choices come from the report itself.
		frappe.call("jail.jail.report.prisoner_inventory.prisoner_inventory.get_camps").then(({ message }) => {
			const filter = report.get_filter("camp");
			filter.df.options = ["", ...message];
			filter.refresh();
			// shortcut: default camp is hard-coded by request, move to Jail Settings if sites differ.
			const preferred = message.length === 1 ? message[0] : message.includes("التكبالي") ? "التكبالي" : null;
			if (preferred && !report.get_filter_value("camp")) report.set_filter_value("camp", preferred);
		});
	},
	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "prisoner_type") value = __(value);
		return default_formatter(value, row, column, data);
	},
};
