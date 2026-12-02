import csv
from pathlib import Path

import frappe

from jail.permissions import INSTRUCTOR_ROLE, MANAGER_ROLE, SUBJECT_DOCTYPE
from ratings.install import import_arabic_translations

TRANSLATIONS = Path(__file__).parent / "translations" / "ar.csv"
DEFAULT_CATEGORY = "Prisoner"


def before_install():
	_ensure_roles()


def after_install():
	_ensure_roles()
	import_arabic_translations(TRANSLATIONS)
	_ensure_prisoner_category()


def after_migrate():
	_ensure_roles()
	import_arabic_translations(TRANSLATIONS)
	_ensure_prisoner_category()


def _ensure_roles():
	for role_name in (MANAGER_ROLE, INSTRUCTOR_ROLE):
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def _ensure_prisoner_category():
	"""Choose the category once; afterwards Jail Settings belongs to the site."""
	if frappe.db.get_single_value("Jail Settings", "prisoner_category"):
		return
	name = _find_existing_category()
	values = {"subject_doctype": SUBJECT_DOCTYPE, "instructor_role": INSTRUCTOR_ROLE}
	if name:
		category = frappe.get_doc("Evaluation Category", name).update(values)
		category.flags.ratings_adopted = True
		category.save(ignore_permissions=True)
	else:
		category = frappe.get_doc(
			{"doctype": "Evaluation Category", "category": DEFAULT_CATEGORY, **values}
		).insert(ignore_permissions=True)

	settings = frappe.get_doc("Jail Settings")
	settings.prisoner_category = category.name
	settings.save(ignore_permissions=True)

	for instructor in set(
		frappe.get_all(
			"Instructor Category",
			filters={"category": category.name, "parenttype": "Instructor"},
			pluck="parent",
		)
	):
		frappe.get_doc("Instructor", instructor).sync_roles()


def _find_existing_category():
	"""A category already named Prisoner, in English or Arabic, that no soldier uses."""
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		arabic = [row[1] for row in csv.reader(file) if len(row) > 1 and row[0] == DEFAULT_CATEGORY]
	for name in (DEFAULT_CATEGORY, *arabic):
		if not frappe.db.exists("Evaluation Category", name):
			continue
		if frappe.db.exists("Soldier", {"category": name}):
			if name == DEFAULT_CATEGORY:
				frappe.throw(
					f"Evaluation Category {name} is used by soldiers. Move them to another category, then retry."
				)
			continue
		return name
