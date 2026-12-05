frappe.pages["prisoner-evaluation"].on_page_load = function (wrapper) {
	new PrisonerEvaluation(wrapper);
};

class PrisonerEvaluation {
	constructor(wrapper) {
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("Prisoner Evaluation Tool"),
			single_column: true,
		});
		this.$main = this.page.main;
		frappe.call("jail.evaluation.get_home").then(({ message }) => {
			this.home = message;
			this.render_form();
		});
	}

	escape(value) {
		return frappe.utils.escape_html(String(value ?? ""));
	}

	field(name) {
		return this.$main.find(`[data-field="${name}"]`);
	}

	options(rows, value_key, label_key) {
		return rows
			.map((row) => `<option value="${this.escape(row[value_key])}">${this.escape(row[label_key])}</option>`)
			.join("");
	}

	render_form() {
		const { templates, camps, date, camp, default_camp } = this.home;
		if (!templates.length) {
			this.$main.html(`<div class="alert alert-info">${__("There are no active templates available.")}</div>`);
			return;
		}
		this.$main.html(`
			<div class="ratings-entry ratings-modern">
				<div class="ratings-entry__filters">
					<div class="form-group"><label>${__("Evaluation Template")}</label>
						<select class="form-control" data-field="template">${this.options(templates, "name", "evaluation_name")}</select></div>
					<div class="form-group"><label>${__("Category")}</label>
						<select class="form-control" data-field="category"></select></div>
					<div class="form-group"><label>${__("Camp")}</label>
						<select class="form-control" data-field="camp" ${camp ? "disabled" : ""}>${camps
							.map((name) => `<option ${name === default_camp ? "selected" : ""}>${this.escape(name)}</option>`)
							.join("")}</select></div>
					<div class="form-group"><label>${__("Scope")}</label>
						<select class="form-control" data-field="scope">
							<option value="Full Jail">${__("Full Jail")}</option>
							<option value="Selected Rooms">${__("Selected Rooms")}</option>
						</select></div>
					<div class="form-group"><label>${__("Date")}</label>
						<input type="date" class="form-control" data-field="date" max="${date}" value="${date}"></div>
				</div>
				<div class="form-group ratings-alsiriya-picker" data-field="rooms"></div>
				<button class="btn btn-default" data-action="load">${__("Load Prisoners")}</button>
				<div data-field="entry-body"></div>
			</div>`);
		this.field("template").on("change", () => this.render_categories());
		this.field("camp").on("change", () => this.render_rooms());
		this.field("scope").on("change", () => this.render_rooms());
		// A list loaded for other choices must not be saved under the new ones.
		this.$main.on("change", ".ratings-entry__filters, .ratings-alsiriya-picker", () =>
			this.field("entry-body").empty()
		);
		this.$main.find('[data-action="load"]').on("click", () => this.load());
		this.render_categories();
		this.render_rooms();
	}

	render_categories() {
		const template = this.home.templates.find((row) => row.name === this.field("template").val());
		this.field("category").html(
			template.categories.map((name) => `<option value="${this.escape(name)}">${this.escape(__(name))}</option>`).join("")
		);
	}

	render_rooms() {
		const show = this.field("scope").val() === "Selected Rooms";
		const camp = this.field("camp").val();
		const rooms = this.home.rooms.filter((row) => row.camp === camp);
		this.field("rooms")
			.toggle(show)
			.html(
				`<label>${__("Rooms")}</label><div>${
					rooms
						.map(
							(row) => `<label class="ratings-alsiriya-option"><input type="checkbox" value="${this.escape(row.name)}">
								<span>${this.escape(row.room_name)}</span></label>`
						)
						.join("") || `<span class="text-muted">${__("No rooms in this camp.")}</span>`
				}</div>`
			);
	}

	selection() {
		const scope = this.field("scope").val();
		return {
			category: this.field("category").val(),
			camp: this.field("camp").val(),
			date: this.field("date").val(),
			scope,
			rooms:
				scope === "Selected Rooms"
					? this.field("rooms").find("input:checked").map((_, input) => input.value).get()
					: [],
		};
	}

	load() {
		const selection = this.selection();
		if (selection.scope === "Selected Rooms" && !selection.rooms.length) {
			frappe.msgprint(__("Select at least one room."));
			return;
		}
		frappe
			.call("jail.evaluation.get_entry_data", { template: this.field("template").val(), ...selection })
			.then(({ message }) => this.render_entry(message, selection));
	}

	score_input(item, css) {
		const maximum = this.maximum(item);
		return `<input type="number" min="0" max="${maximum}" step="0.01" class="form-control ${css}" data-item="${this.escape(item.name)}">`;
	}

	maximum(item) {
		return this.data.template.calculation_method === "Sum" ? item.maximum_score : 100;
	}

	render_entry(data, selection) {
		this.data = data;
		this.loaded = selection;
		const { template, prisoners, already_recorded } = data;
		const is_group = template.evaluation_type === "Group";
		const nothing = !template.count_only && !prisoners.length;

		const recorded = already_recorded.length && !template.count_only
			? `<div class="alert alert-warning">${__("Already recorded today for")}: ${already_recorded.map((name) => this.escape(name)).join(", ")}</div>`
			: "";
		const strength = template.count_only
			? `<div class="ratings-count-fields">
					<label>${__("Total Strength")}<input type="number" min="0" step="1" class="form-control" data-field="total-strength" value="${prisoners.length + already_recorded.length}"></label>
					<label>${__("Absent Count")}<input type="number" min="0" step="1" class="form-control" data-field="absent-count" value="0"></label>
				</div>`
			: `<p class="text-muted">${__("Prisoners in custody")}: ${prisoners.length}</p>`;
		const group_scores = is_group && !nothing
			? `<div class="ratings-group-scores"><h4>${__("Group Scores")}</h4><div class="row">${template.items
					.map(
						(item) => `<div class="col-sm-3 form-group"><label>${this.escape(item.item_name)} (${this.maximum(item)})</label>
							${this.score_input(item, "jail-group-score")}</div>`
					)
					.join("")}</div></div>`
			: "";
		const headings = is_group
			? ""
			: template.items.map((item) => `<th>${this.escape(item.item_name)} (${this.maximum(item)})</th>`).join("");
		const table = template.count_only || nothing
			? ""
			: `<div class="table-responsive"><table class="table table-bordered jail-attendees">
					<thead><tr><th>${__("Prisoner")}</th><th>${__("Room / Cell")}</th><th>${__("Status")}</th>${headings}</tr></thead>
					<tbody>${prisoners
						.map(
							(row) => `<tr data-prisoner="${this.escape(row.name)}">
								<td>${this.escape(row.prisoner_name)} <span class="text-muted">${this.escape(row.name)}</span></td>
								<td>${this.escape(row.room_name)}</td>
								<td><select class="form-control jail-status"><option value="Present">${__("Present")}</option><option value="Absent">${__("Absent")}</option></select></td>
								${is_group ? "" : template.items.map((item) => `<td>${this.score_input(item, "jail-score")}</td>`).join("")}
							</tr>`
						)
						.join("")}</tbody></table></div>`;

		this.field("entry-body").html(`
			<div class="ratings-entry__results">
				${recorded}
				<h3>${this.escape(template.evaluation_name)}</h3>
				${strength}${group_scores}${table}
				${nothing ? `<div class="alert alert-warning">${__("There are no prisoners left to evaluate.")}</div>` : ""}
				<button class="btn btn-primary" data-action="save" ${nothing ? "disabled" : ""}>${__("Save Evaluation Results")}</button>
			</div>`);
		this.$main.find('[data-action="save"]').on("click", () => this.save());
		this.$main.find(".jail-status").on("change", function () {
			const absent = this.value === "Absent";
			$(this).closest("tr").toggleClass("ratings-absent-row", absent).find(".jail-score").prop("disabled", absent);
		});
	}

	scores($inputs) {
		return $inputs.map((_, input) => ({ evaluation_item: input.dataset.item, score: input.value })).get();
	}

	save() {
		const { template } = this.data;
		const $inputs = this.$main.find(".jail-group-score, .jail-score:enabled");
		if ($inputs.toArray().some((input) => input.value === "")) {
			frappe.msgprint(__("Enter a score for every item before submitting."));
			return;
		}
		const payload = {
			...this.loaded,
			evaluation_template: template.name,
			group_scores: this.scores(this.$main.find(".jail-group-score")),
			attendees: this.$main
				.find(".jail-attendees tbody tr")
				.map((_, row) => ({
					prisoner: row.dataset.prisoner,
					status: $(row).find(".jail-status").val(),
					item_scores: this.scores($(row).find(".jail-score:enabled")),
				}))
				.get(),
		};
		if (template.count_only) {
			payload.total_strength = this.field("total-strength").val();
			payload.absent_count = this.field("absent-count").val();
		}
		if (this.saving) return;
		this.saving = true;
		const request = frappe.call({ method: "jail.evaluation.save_evaluation", args: { payload }, freeze: true });
		request.always(() => (this.saving = false));
		request.then(({ message }) => {
			frappe.show_alert({ message: __("Evaluation saved"), indicator: "green" });
			this.field("entry-body").empty();
			if (message.group_result) frappe.set_route("Form", "Prisoner Group Evaluation Log", message.group_result);
			else frappe.set_route("List", "Prisoner Evaluation Log", { session: message.name });
		});
	}
}
