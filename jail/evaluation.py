"""Server side of the Prisoner Evaluation Tool. Templates and scoring come from Ratings."""

import frappe
from frappe import _
from frappe.utils import today

from jail.custody import get_stays_on
from jail.permissions import SUBJECT_DOCTYPE, get_instructor, is_system_manager
from ratings.ratings.roster import get_categories
from ratings.ratings.scoring import (
	dump_item_scores,
	get_template_categories,
	get_template_items,
	lock,
	parse_item_scores,
	parse_payload,
	validate_date,
)

FULL_JAIL = "Full Jail"
SELECTED_ROOMS = "Selected Rooms"


def get_evaluator():
	"""Name, camp and categories of the current evaluator. A System Manager covers every camp."""
	instructor = get_instructor()
	if is_system_manager():
		return frappe._dict(
			name=instructor.name if instructor else None,
			camp=None,
			categories=get_categories(SUBJECT_DOCTYPE),
		)
	if not instructor:
		frappe.throw(_("Your user is not linked to an Instructor with a prisoner category."), frappe.PermissionError)
	return instructor


def check_access(evaluator, template, category, camp):
	if not template.is_active:
		frappe.throw(_("This evaluation template is inactive."))
	if category not in evaluator.categories or category not in get_template_categories(template.name):
		frappe.throw(
			_("You are not permitted to use this evaluation template for the selected category."),
			frappe.PermissionError,
		)
	if not camp:
		frappe.throw(_("Select the camp."))
	if evaluator.camp and camp != evaluator.camp:
		frappe.throw(_("You can only evaluate prisoners in your camp."), frappe.PermissionError)


def clean_rooms(scope, rooms, camp):
	if scope != SELECTED_ROOMS:
		return []
	rooms = list(dict.fromkeys(rooms or []))
	if not rooms:
		frappe.throw(_("Select at least one room."))
	if frappe.db.count("Jail Room", {"name": ["in", rooms], "camp": camp}) != len(rooms):
		frappe.throw(_("Every selected room must belong to the selected camp."))
	return rooms


def get_roster(camp, rooms, category, date, template=None):
	"""Prisoners in custody on `date`, without those already recorded with `template`."""
	stays = {stay.prisoner: stay for stay in get_stays_on(date, camp=camp, rooms=rooms)}
	recorded = set()
	if template and stays:
		recorded = set(
			frappe.get_all(
				"Prisoner Evaluation Log",
				filters={"evaluation_template": template, "date": date, "prisoner": ["in", list(stays)]},
				pluck="prisoner",
			)
		)
	prisoners = frappe.get_all(
		"Prisoner",
		filters={"name": ["in", list(stays) or [""]], "category": category},
		fields=["name", "prisoner_name", "prisoner_type"],
		order_by="prisoner_name",
	)
	for prisoner in prisoners:
		prisoner.custody = stays[prisoner.name].name
		prisoner.room = stays[prisoner.name].room
	return [p for p in prisoners if p.name not in recorded], [p for p in prisoners if p.name in recorded]


def is_count_only(template):
	return template.evaluation_type == "Group" and template.attendance_mode == "Count Only"


@frappe.whitelist()
def get_home():
	evaluator = get_evaluator()
	templates = []
	for template in frappe.get_all(
		"Evaluation Template",
		filters={"is_active": 1},
		fields=["name", "evaluation_name", "evaluation_type"],
		order_by="evaluation_name",
	):
		template.categories = [c for c in get_template_categories(template.name) if c in evaluator.categories]
		if template.categories:
			templates.append(template)
	camps = [evaluator.camp] if evaluator.camp else frappe.get_all("Camp", pluck="name", order_by="name")
	# Start on the camp holding the most prisoners, so the first load is not an empty camp.
	held = frappe.get_all(
		"Prisoner Custody", filters={"status": "Ongoing", "camp": ["in", camps or [""]]}, pluck="camp"
	)
	return {
		"date": today(),
		"camp": evaluator.camp,
		"camps": camps,
		"default_camp": max(camps, key=held.count) if camps else None,
		"templates": templates,
		"rooms": frappe.get_all(
			"Jail Room",
			filters={"camp": ["in", camps or [""]]},
			fields=["name", "room_name", "camp"],
			order_by="room_name",
		),
	}


@frappe.whitelist()
def get_entry_data(template, category, camp, date=None, scope=FULL_JAIL, rooms=None):
	evaluator = get_evaluator()
	template = frappe.get_doc("Evaluation Template", template)
	check_access(evaluator, template, category, camp)
	rooms = clean_rooms(scope, parse_payload(rooms or [], list, _("Invalid evaluation data.")), camp)
	roster, recorded = get_roster(camp, rooms, category, validate_date(date), template.name)
	room_names = dict(frappe.get_all("Jail Room", filters={"camp": camp}, fields=["name", "room_name"], as_list=True))
	for prisoner in roster:
		prisoner.room_name = room_names.get(prisoner.room)
	return {
		"template": {
			"name": template.name,
			"evaluation_name": template.evaluation_name,
			"evaluation_type": template.evaluation_type,
			"calculation_method": template.calculation_method,
			"count_only": is_count_only(template),
			"items": get_template_items(template.name),
		},
		"prisoners": roster,
		"already_recorded": [p.prisoner_name for p in recorded],
	}


@frappe.whitelist(methods=["POST"])
def save_evaluation(payload):
	evaluator = get_evaluator()
	payload = frappe._dict(parse_payload(payload, dict, _("Invalid evaluation data.")))
	lock("Camp", [payload.camp])
	attendees = []
	for row in payload.attendees or []:
		if not isinstance(row, dict):
			frappe.throw(_("Invalid attendee data."))
		row = frappe._dict(row)
		attendees.append(
			{
				"prisoner": row.prisoner,
				"status": row.status,
				"item_scores": dump_item_scores(parse_item_scores(row.item_scores)),
			}
		)
	session = frappe.get_doc(
		{
			"doctype": "Prisoner Evaluation Session",
			"instructor": evaluator.name,
			"evaluation_template": payload.evaluation_template,
			"category": payload.category,
			"camp": payload.camp,
			"date": validate_date(payload.date),
			"scope": payload.scope or FULL_JAIL,
			"rooms": [{"room": room} for room in payload.rooms or []],
			"total_strength": payload.total_strength,
			"absent_count": payload.absent_count,
			"group_scores": [
				{"evaluation_item": row.get("evaluation_item"), "score": row.get("score")}
				for row in payload.group_scores or []
			],
			"attendees": attendees,
		}
	)
	session.flags.jail_tool = True
	session.flags.ignore_permissions = True
	session.insert()
	session.submit()
	return {
		"name": session.name,
		"results": frappe.db.count("Prisoner Evaluation Log", {"session": session.name}),
		"group_result": frappe.db.get_value("Prisoner Group Evaluation Log", {"session": session.name}),
	}
