"""Managers see every camp. Jail Instructors see their camp, and only their prisoner categories."""

import frappe
from frappe import _

from ratings.ratings.roster import get_categories

SUBJECT_DOCTYPE = "Prisoner"
MANAGER_ROLE = "Jail Manager"
INSTRUCTOR_ROLE = "Jail Instructor"


def is_manager(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or bool({MANAGER_ROLE, "System Manager"} & set(frappe.get_roles(user)))


def is_system_manager(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def has_app_permission():
	"""Whether the Jail tile is shown to the current user."""
	return is_manager() or INSTRUCTOR_ROLE in frappe.get_roles()


def only_managers():
	if not is_manager():
		frappe.throw(_("Only a Jail Manager can do this."), frappe.PermissionError)


def get_instructor(user=None):
	"""The user's Instructor with its prisoner categories, or None if they evaluate no prisoners."""
	user = user or frappe.session.user
	if INSTRUCTOR_ROLE not in frappe.get_roles(user):
		return None
	instructor = frappe.db.get_value("Instructor", {"user": user}, ["name", "camp"], as_dict=True)
	if not instructor:
		return None
	instructor.categories = frappe.get_all(
		"Instructor Category",
		filters={
			"parent": instructor.name,
			"parenttype": "Instructor",
			"category": ["in", get_categories(SUBJECT_DOCTYPE) or [""]],
		},
		pluck="category",
	)
	return instructor if instructor.categories else None


def _query(doctype, user, by_category):
	if is_manager(user):
		return ""
	instructor = get_instructor(user)
	if not instructor:
		return "1=0"
	condition = f"`tab{doctype}`.camp = {frappe.db.escape(instructor.camp)}"
	if by_category:
		categories = ", ".join(frappe.db.escape(category) for category in instructor.categories)
		condition += f" and `tab{doctype}`.category in ({categories})"
	return condition


def get_room_query(user=None):
	return _query("Jail Room", user, by_category=False)


def get_prisoner_query(user=None):
	return _query("Prisoner", user, by_category=True)


def get_custody_query(user=None):
	condition = _query("Prisoner Custody", user, by_category=False)
	if not condition or condition == "1=0":
		return condition
	# A custody has no category of its own, so it follows its prisoner.
	categories = ", ".join(frappe.db.escape(c) for c in get_instructor(user).categories)
	return (
		f"{condition} and `tabPrisoner Custody`.prisoner in "
		f"(select name from `tabPrisoner` where category in ({categories}))"
	)


def get_session_query(user=None):
	return _query("Prisoner Evaluation Session", user, by_category=True)


def get_log_query(user=None):
	return _query("Prisoner Evaluation Log", user, by_category=True)


def get_group_log_query(user=None):
	return _query("Prisoner Group Evaluation Log", user, by_category=True)


def has_camp_permission(doc, ptype=None, user=None):
	if is_manager(user):
		return True
	instructor = get_instructor(user)
	if not instructor or doc.camp != instructor.camp:
		return False
	if doc.doctype == "Prisoner Custody":
		return frappe.db.get_value("Prisoner", doc.prisoner, "category") in instructor.categories
	return True


def has_category_permission(doc, ptype=None, user=None):
	if is_manager(user):
		return True
	instructor = get_instructor(user)
	return bool(instructor) and doc.camp == instructor.camp and doc.category in instructor.categories
