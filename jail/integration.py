"""Everything Jail adds to Ratings and Frappe. Ratings itself knows nothing about Jail."""

import frappe
from frappe import _

from jail.custody import get_stays_on
from jail.permissions import MANAGER_ROLE, SUBJECT_DOCTYPE, is_manager
from ratings.ratings.roster import get_categories

DIRECTORY_ROLE = "Ratings Directory Reader"

# Prisoner field -> Soldier field, for military prisoners.
SOLDIER_FIELDS = {
	"prisoner_name": "soldier_name",
	"military_number": "military_number",
	"photo": "photo",
	"phone": "phone",
}


def get_roster_statuses(soldiers, date):
	soldier_by_prisoner = dict(
		frappe.get_all(
			"Prisoner",
			filters={"soldier": ["in", list(soldiers) or [""]]},
			fields=["name", "soldier"],
			as_list=True,
		)
	)
	return {
		soldier_by_prisoner[stay.prisoner]: "In Jail"
		for stay in get_stays_on(date, prisoners=soldier_by_prisoner)
	}


def get_soldier_dashboard(data):
	data["transactions"].append({"label": _("Jail"), "items": ["Prisoner"]})
	return data


def get_soldier_values(soldier):
	values = frappe.db.get_value("Soldier", soldier, list(SOLDIER_FIELDS.values()), as_dict=True) or {}
	return {field: values.get(source) for field, source in SOLDIER_FIELDS.items()}


def sync_prisoner_from_soldier(doc, method=None, *args):
	prisoner = frappe.db.get_value("Prisoner", {"soldier": doc.name}, ["name", *SOLDIER_FIELDS], as_dict=True)
	if not prisoner:
		return
	values = get_soldier_values(doc.name)
	if any(prisoner[field] != value for field, value in values.items()):
		frappe.db.set_value("Prisoner", prisoner.name, values)


def sync_directory_role(doc, method=None):
	"""Jail Managers look up soldiers and camps, so they carry the read-only directory role."""
	roles = {row.role for row in doc.roles}
	before = doc.get_doc_before_save()
	was_manager = bool(before) and MANAGER_ROLE in {row.role for row in before.roles}
	if MANAGER_ROLE in roles and DIRECTORY_ROLE not in roles:
		doc.append("roles", {"role": DIRECTORY_ROLE})
	elif was_manager and MANAGER_ROLE not in roles:
		doc.roles = [row for row in doc.roles if row.role != DIRECTORY_ROLE]


def protect_prisoner_categories(doc, method=None):
	"""Who evaluates prisoners, where, and under which user, is decided by Jail Managers."""
	if is_manager():
		return
	prisoner_categories = set(get_categories(SUBJECT_DOCTYPE))

	def access(instructor):
		categories = {row.category for row in instructor.categories} & prisoner_categories if instructor else set()
		return (categories, instructor.user, instructor.camp) if categories else None

	after = None if method == "on_trash" else access(doc)
	if after != access(doc if method == "on_trash" else doc.get_doc_before_save()):
		frappe.throw(_("Only a Jail Manager can change who evaluates prisoners."), frappe.PermissionError)


@frappe.whitelist()
def get_open_count(doctype, name, items=None):
	from frappe.desk.notifications import get_open_count as original

	out = original(doctype, name, items) or {}
	counts = out.get("count") or {}
	for key in ("external_links_found", "internal_links_found"):
		if key in counts:
			counts[key] = [row for row in counts[key] if frappe.has_permission(row["doctype"], "read")]
	return out
