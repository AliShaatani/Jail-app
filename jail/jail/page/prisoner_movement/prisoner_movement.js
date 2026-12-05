frappe.pages["prisoner-movement"].on_page_load = function (wrapper) {
	wrapper.movement = new PrisonerMovement(wrapper);
};

frappe.pages["prisoner-movement"].on_page_show = function (wrapper) {
	wrapper.movement?.apply_route_options();
};

class PrisonerMovement {
	constructor(wrapper) {
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("Prisoner Entry / Exit"),
			single_column: true,
		});
		this.state = { action: "Entry", mode: "One", camp: null, prisoner: null };
		this.camps = {}; // prisoner -> camp, for the room lists
		this.page.main.addClass("ratings-modern");
		this.$head = $('<div class="ratings-entry__results"></div>').appendTo(this.page.main);
		this.$body = $('<div class="ratings-entry__results"></div>').appendTo(this.page.main);
		this.page.set_primary_action(__("Save"), () => this.save());
		this.page.set_secondary_action(__("Today"), () => this.set_today());
		this.make_head();
		this.make_body();
	}

	apply_route_options() {
		const options = frappe.route_options;
		if (!options || !options.prisoner) return;
		frappe.route_options = null;
		this.state = { ...this.state, action: options.action || "Entry", mode: "One", prisoner: options.prisoner };
		this.make_head();
		this.make_body();
	}

	make_head() {
		this.$head.empty();
		this.head = new frappe.ui.FieldGroup({
			parent: this.$head,
			fields: [
				{
					fieldname: "action",
					label: __("Action / Movement"),
					fieldtype: "Select",
					options: [
						{ value: "Entry", label: __("Entry") },
						{ value: "Exit", label: __("Exit") },
					],
					default: this.state.action,
					onchange: () => this.on_head_change("action"),
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "mode",
					label: __("Prisoners"),
					fieldtype: "Select",
					options: [
						{ value: "One", label: __("One prisoner") },
						{ value: "Many", label: __("Many prisoners") },
					],
					default: this.state.mode,
					onchange: () => this.on_head_change("mode"),
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "camp",
					label: __("Camp"),
					fieldtype: "Link",
					options: "Camp",
					default: this.state.camp,
					onchange: () => this.on_head_change("camp"),
				},
			],
		});
		this.head.make();
	}

	on_head_change(fieldname) {
		const value = this.head.get_value(fieldname) || null;
		// Controls also fire while they are being drawn.
		if (value === this.state[fieldname]) return;
		this.state[fieldname] = value;
		// Rooms and the list of prisoners depend on the action and camp, so start again.
		this.state.prisoner = null;
		this.make_body();
	}

	get is_entry() {
		return this.state.action === "Entry";
	}

	row_fields(in_grid) {
		const me = this;
		const fields = [
			{
				fieldname: "prisoner",
				label: __("Prisoner"),
				fieldtype: "Link",
				options: "Prisoner",
				reqd: 1,
				in_list_view: 1,
				columns: 3,
				get_query: () => ({
					query: "jail.movement.search_prisoners",
					filters: { action: this.state.action, camp: this.state.camp || "" },
				}),
				// In the table each row's room list follows that row's prisoner.
				onchange: in_grid
					? function () {
							me.get_camp(this.get_value());
					  }
					: null,
			},
			{
				fieldname: "date",
				label: this.is_entry ? __("Entry Date") : __("Exit Date"),
				fieldtype: "Datetime",
				reqd: 1,
				in_list_view: 1,
				columns: 2,
			},
		];
		if (this.is_entry) {
			fields.push(
				{
					fieldname: "room",
					label: __("Room / Cell"),
					fieldtype: "Link",
					options: "Jail Room",
					in_list_view: 1,
					columns: 2,
					get_query: (row) => ({
						filters: { camp: (in_grid && this.camps[row?.prisoner]) || this.state.camp || "" },
					}),
				},
				{
					fieldname: "offense",
					label: __("Offense / Crime"),
					fieldtype: in_grid ? "Small Text" : "Text",
					in_list_view: 1,
					columns: 3,
				}
			);
		}
		return fields;
	}

	make_body() {
		this.$body.empty();
		const single = this.state.mode === "One";
		const fields = single
			? this.row_fields(false)
			: [
					{
						fieldname: "rows",
						fieldtype: "Table",
						label: __("Prisoners"),
						cannot_add_rows: false,
						in_place_edit: true,
						data: [],
						get_data: () => this.body?.fields_dict.rows.df.data || [],
						fields: this.row_fields(true),
					},
			  ];
		this.body = new frappe.ui.FieldGroup({ parent: this.$body, fields });
		this.body.make();
		if (single) {
			const prisoner = this.body.get_field("prisoner");
			prisoner.df.onchange = () => (this.is_entry ? this.fill_camp() : this.show_stay());
			if (this.state.prisoner) prisoner.set_value(this.state.prisoner);
		}
	}

	// An entry with no camp chosen takes the prisoner's camp, so the room list has something to show.
	fill_camp() {
		const prisoner = this.body.get_value("prisoner");
		if (!prisoner || this.state.camp) return;
		this.get_camp(prisoner).then((camp) => {
			if (!camp || this.state.camp) return;
			// Set state first so the head's onchange sees no change and keeps the chosen prisoner.
			this.state.camp = camp;
			this.head.set_value("camp", camp);
		});
	}

	get_camp(prisoner) {
		if (!prisoner) return Promise.resolve(null);
		if (prisoner in this.camps) return Promise.resolve(this.camps[prisoner]);
		return frappe.db.get_value("Prisoner", prisoner, "camp").then(({ message }) => {
			this.camps[prisoner] = message?.camp || null;
			return this.camps[prisoner];
		});
	}

	show_stay() {
		const prisoner = this.body.get_value("prisoner");
		const field = this.body.get_field("prisoner");
		field.set_description("");
		if (!prisoner) return;
		frappe.call("jail.movement.get_ongoing_stay", { prisoner }).then(({ message }) => {
			if (!message) return;
			field.set_description(
				`${__("Entry Date")}: ${frappe.datetime.str_to_user(message.entry_date)} · ${frappe.utils.escape_html(message.camp)}`
			);
		});
	}

	set_today() {
		const now = frappe.datetime.now_datetime();
		if (this.state.mode === "One") {
			this.body.set_value("date", now);
			return;
		}
		const grid = this.body.get_field("rows").grid;
		for (const row of grid.get_data()) row.date = now;
		grid.refresh();
	}

	get_rows() {
		if (this.state.mode === "One") {
			const values = this.body.get_values();
			return values ? [values] : null;
		}
		const rows = this.body
			.get_field("rows")
			.grid.get_data()
			.filter((row) => row.prisoner || row.date || row.room || row.offense);
		if (!rows.length) {
			frappe.msgprint(__("Select at least one prisoner."));
			return null;
		}
		return rows.map(({ prisoner, date, room, offense }) => ({ prisoner, date, room, offense }));
	}

	save() {
		if (this.is_entry && !this.state.camp) {
			frappe.msgprint(__("Select the camp."));
			return;
		}
		const rows = this.get_rows();
		if (!rows) return;
		frappe
			.call({
				method: "jail.movement.save_movements",
				args: { action: this.state.action, camp: this.state.camp, rows },
				freeze: true,
			})
			.then(({ message }) => {
				frappe.show_alert({
					message: __("Saved {0} custody record(s)", [message.length]),
					indicator: "green",
				});
				this.state.prisoner = null;
				this.make_body();
			});
	}
}
