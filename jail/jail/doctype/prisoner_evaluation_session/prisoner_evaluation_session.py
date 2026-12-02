import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from jail import evaluation
from ratings.ratings import scoring

LOGS = ("Prisoner Evaluation Log", "Prisoner Group Evaluation Log")


class PrisonerEvaluationSession(Document):
	def validate(self):
		if not self.flags.jail_tool:
			frappe.throw(_("Create evaluations with the Prisoner Evaluation Tool."), frappe.PermissionError)
		scoring.validate_date(self.date)
		self.load_template()
		self.load_rooms()
		if self.attendance_mode == "Count Only":
			self.attendees = []
			scoring.validate_counts(self)
			self.warn_about_strength()
			self.validate_count_only_duplicate()
		else:
			self.validate_attendees()
		if self.evaluation_type == "Group":
			scoring.require_present(self.present_count)
			_total, self.final_percentage = self.score(self.group_scores)
		else:
			self.group_scores = []
			present = [row.percentage for row in self.attendees if row.status == "Present"]
			self.final_percentage = sum(present) / len(present) if present else 0

	def warn_about_strength(self):
		present, recorded = evaluation.get_roster(self.camp, self._rooms, self.category, self.date)
		registered = len(present) + len(recorded)
		if self.total_strength > registered:
			frappe.msgprint(
				_("Total Strength is higher than the registered strength ({0}).").format(registered),
				indicator="orange",
				alert=True,
			)

	def load_template(self):
		template = frappe.get_doc("Evaluation Template", self.evaluation_template)
		evaluation.check_access(evaluation.get_evaluator(), template, self.category, self.camp)
		self.evaluation_type = template.evaluation_type
		self.calculation_method = template.calculation_method
		self.attendance_mode = "Count Only" if evaluation.is_count_only(template) else "Roster"
		self.maximum_score = template.maximum_score if template.calculation_method == "Sum" else 100
		self._items = {item.name: item for item in scoring.get_template_items(template.name)}
		self.item_count = len(self._items)

	def load_rooms(self):
		rooms = evaluation.clean_rooms(self.scope, [row.room for row in self.rooms], self.camp)
		self.set("rooms", [{"room": room} for room in rooms])
		self._rooms = rooms

	def score(self, rows):
		return scoring.validate_scores(rows, self._items, self.calculation_method, self.maximum_score)

	def validate_attendees(self):
		roster, _recorded = evaluation.get_roster(
			self.camp, self._rooms, self.category, self.date, self.evaluation_template
		)
		roster = {prisoner.name: prisoner for prisoner in roster}
		names = [row.prisoner for row in self.attendees]
		if not roster:
			frappe.throw(_("There are no prisoners left to evaluate."))
		if len(names) != len(set(names)) or set(names) != set(roster):
			frappe.throw(_("The prisoners in custody have changed. Load the list again."))
		for row in self.attendees:
			prisoner = roster[row.prisoner]
			row.prisoner_name = prisoner.prisoner_name
			row.custody = prisoner.custody
			row.room = prisoner.room
			row.total_score = row.percentage = 0
			if row.status not in ("Present", "Absent"):
				frappe.throw(_("Attendance status must be Present or Absent."))
			if row.status == "Present" and self.evaluation_type == "Individual":
				scores = scoring.parse_item_scores(row.item_scores)
				row.total_score, row.percentage = self.score(scores)
				row.item_scores = scoring.dump_item_scores(scores)
			else:
				row.item_scores = "[]"
		self.total_strength = len(self.attendees)
		self.absent_count = sum(row.status == "Absent" for row in self.attendees)
		self.present_count = self.total_strength - self.absent_count

	def validate_count_only_duplicate(self):
		for other in frappe.get_all(
			"Prisoner Evaluation Session",
			filters={
				"evaluation_template": self.evaluation_template,
				"date": self.date,
				"camp": self.camp,
				"category": self.category,
				"attendance_mode": "Count Only",
				"docstatus": 1,
				"name": ["!=", self.name or ""],
			},
			fields=["name", "scope"],
		):
			rooms = set(
				frappe.get_all(
					"Prisoner Session Room",
					filters={"parent": other.name, "parenttype": "Prisoner Evaluation Session"},
					pluck="room",
				)
			)
			if evaluation.FULL_JAIL in (self.scope, other.scope) or rooms & set(self._rooms):
				frappe.throw(_("This evaluation is already recorded for some of these rooms on this date."))

	def on_submit(self):
		common = {
			field: self.get(field)
			for field in ("instructor", "evaluation_template", "date", "category", "camp")
		} | {"session": self.name}
		group_scores = list(self.group_scores)
		if self.evaluation_type == "Group":
			self.create_log(
				"Prisoner Group Evaluation Log",
				**common,
				scope=self.scope,
				rooms=[{"room": room} for room in self._rooms],
				total_strength=self.total_strength,
				present_count=self.present_count,
				absent_count=self.absent_count,
				percentage=self.final_percentage,
				items=as_items(group_scores),
			)
		for row in self.attendees:
			scores, total, percentage = [], 0, 0
			if row.status == "Present":
				if self.evaluation_type == "Group":
					scores, percentage = group_scores, self.final_percentage
				else:
					scores, percentage = scoring.parse_item_scores(row.item_scores), row.percentage
				total = sum(flt(score.score) for score in scores)
			self.create_log(
				"Prisoner Evaluation Log",
				**common,
				prisoner=row.prisoner,
				prisoner_name=row.prisoner_name,
				custody=row.custody,
				room=row.room,
				status=row.status,
				total_score=total,
				maximum_score=self.item_count * 100
				if self.calculation_method == "Average"
				else self.maximum_score,
				percentage=percentage,
				items=as_items(scores),
			)

	def create_log(self, doctype, **values):
		log = frappe.get_doc({"doctype": doctype, **values})
		log.flags.jail_generated = True
		log.insert(ignore_permissions=True)

	def on_cancel(self):
		for doctype in LOGS:
			for name in frappe.get_all(doctype, filters={"session": self.name}, pluck="name"):
				frappe.delete_doc(
					doctype, name, force=True, ignore_permissions=True, flags={"jail_generated": True}
				)


def as_items(scores):
	return [
		{"item_name": row.item_name, "maximum_score": flt(row.maximum_score), "score": flt(row.score)}
		for row in scores
	]
