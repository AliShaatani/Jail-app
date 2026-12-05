import frappe
from frappe import _

from jail.custody import count_completed
from jail.permissions import get_instructor, is_manager


def execute(filters=None):
	filters = frappe._dict(filters or {})
	camp = get_camp(filters.camp)
	types = frappe.get_meta("Prisoner").get_options("prisoner_type").split("\n")
	# get_list, not get_all: instructors only see prisoners of their own categories.
	rows = frappe.get_list(
		"Prisoner Custody",
		filters={"status": "Ongoing", **({"camp": camp} if camp else {})},
		fields=["name as custody", "camp", "prisoner", "prisoner_name", "prisoner_type", "room", "entry_date"],
		order_by="entry_date",
		limit=0,
	)
	previous = count_completed([row.prisoner for row in rows])
	for row in rows:
		row.previous_entries = previous.get(row.prisoner, 0)
	rows.sort(key=lambda row: types.index(row.prisoner_type) if row.prisoner_type in types else len(types))

	summary = [
		{
			"label": _("Total {0}").format(_(prisoner_type)),
			"value": sum(row.prisoner_type == prisoner_type for row in rows),
			"datatype": "Int",
			"indicator": "Blue",
		}
		for prisoner_type in types
	]
	summary.append({"label": _("Grand Total"), "value": len(rows), "datatype": "Int", "indicator": "Green"})
	return get_columns(), rows, None, None, summary


def get_camp(camp):
	if is_manager():
		return camp  # blank: every camp
	instructor = get_instructor()
	if not instructor:
		frappe.throw(_("Your user is not linked to an Instructor with a prisoner category."), frappe.PermissionError)
	# Whatever the browser asked for, an instructor gets their own camp.
	return instructor.camp


@frappe.whitelist()
def get_camps():
	if is_manager():
		return frappe.get_all("Camp", pluck="name", order_by="name")
	instructor = get_instructor()
	return [instructor.camp] if instructor else []


def get_columns():
	return [
		{"label": _("Prisoner"), "fieldname": "prisoner", "fieldtype": "Link", "options": "Prisoner", "width": 180},
		{"label": _("Prisoner Name"), "fieldname": "prisoner_name", "fieldtype": "Data", "width": 200},
		{"label": _("Prisoner Type"), "fieldname": "prisoner_type", "fieldtype": "Data", "width": 120},
		{"label": _("Camp"), "fieldname": "camp", "fieldtype": "Data", "width": 140},
		{"label": _("Room / Cell"), "fieldname": "room", "fieldtype": "Link", "options": "Jail Room", "width": 140},
		{"label": _("Entry Date"), "fieldname": "entry_date", "fieldtype": "Datetime", "width": 180},
		{"label": _("Previous Entries"), "fieldname": "previous_entries", "fieldtype": "Int", "width": 180},
		{"label": _("Custody"), "fieldname": "custody", "fieldtype": "Link", "options": "Prisoner Custody", "width": 130},
	]
