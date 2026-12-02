"""Server side of the Prisoner Entry / Exit tool."""

import frappe
from frappe import _
from frappe.utils import escape_html, get_datetime

from jail.custody import get_ongoing
from jail.permissions import only_managers
from ratings.ratings.scoring import parse_payload

ACTIONS = ("Entry", "Exit")


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_prisoners(doctype, txt, searchfield, start, page_len, filters):
	"""Prisoners who can make this movement: any camp for an entry, the chosen camp for an exit."""
	only_managers()
	filters = frappe.parse_json(filters) or {}
	conditions = ["(p.name like %(txt)s or p.prisoner_name like %(txt)s or p.military_number like %(txt)s or p.national_id like %(txt)s)"]
	if filters.get("action") == "Exit":
		conditions.append("c.name is not null")
		if filters.get("camp"):
			conditions.append("c.camp = %(camp)s")
	else:
		conditions.append("c.name is null")
	return frappe.db.sql(
		f"""
		select p.name, p.prisoner_name, p.prisoner_type, p.military_number
		from `tabPrisoner` p
		left join `tabPrisoner Custody` c on c.active_prisoner = p.name
		where {" and ".join(conditions)}
		order by p.prisoner_name
		limit %(start)s, %(page_len)s
		""",
		{
			"txt": f"%{txt}%",
			"camp": filters.get("camp"),
			"start": int(start or 0),
			"page_len": int(page_len or 20),
		},
	)


@frappe.whitelist()
def get_ongoing_stay(prisoner):
	only_managers()
	return get_ongoing([prisoner]).get(prisoner)


@frappe.whitelist(methods=["POST"])
def save_movements(action, rows, camp=None):
	"""Record every row, or none: one bad row cancels the whole batch and names itself."""
	only_managers()
	if action not in ACTIONS:
		frappe.throw(_("Choose Entry or Exit."))
	rows = parse_payload(rows or [], list, _("Invalid data."))
	if any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Invalid data."))
	rows = [frappe._dict(row) for row in rows]
	if not rows:
		frappe.throw(_("Select at least one prisoner."))
	if action == "Entry" and not camp:
		frappe.throw(_("Select the camp."))

	errors, saved, seen = [], [], set()
	savepoint = "jail_movement"
	frappe.db.savepoint(savepoint)
	# Lock in one order, so two overlapping batches cannot deadlock.
	for index, row in sorted(enumerate(rows, start=1), key=lambda item: item[1].prisoner or ""):
		try:
			if not row.prisoner or not row.date:
				frappe.throw(_("Prisoner and date are required."))
			try:
				row.date = get_datetime(row.date)
			except (ValueError, OverflowError, TypeError):
				frappe.throw(_("Invalid data."))
			if row.prisoner in seen:
				frappe.throw(_("The prisoner is listed more than once."))
			seen.add(row.prisoner)
			saved.append(_enter(row, camp) if action == "Entry" else _exit(row, camp))
		except frappe.ValidationError as error:
			# Reported together below instead of one pop-up for each row.
			frappe.clear_messages()
			errors.append((index, str(error)))
	if errors:
		frappe.db.rollback(save_point=savepoint)
		frappe.throw(
			"<br>".join(
				_("Row {0}: {1}").format(index, message) for index, message in sorted(errors)
			),
			title=_("Nothing was saved"),
		)
	return saved


def _enter(row, camp):
	if not frappe.db.exists("Prisoner", row.prisoner):
		frappe.throw(_("Prisoner {0} does not exist.").format(escape_html(row.prisoner)))
	custody = frappe.get_doc(
		{
			"doctype": "Prisoner Custody",
			"prisoner": row.prisoner,
			"camp": camp,
			"room": row.room,
			"offense": row.offense,
			"entry_date": row.date,
		}
	)
	custody.flags.jail_tool = True
	return custody.insert(ignore_permissions=True).name


def _exit(row, camp):
	stay = get_ongoing([row.prisoner]).get(row.prisoner)
	if not stay:
		frappe.throw(_("{0} has no ongoing stay.").format(escape_html(row.prisoner)))
	if camp and stay.camp != camp:
		frappe.throw(_("{0} is held in camp {1}.").format(escape_html(row.prisoner), stay.camp))
	custody = frappe.get_doc("Prisoner Custody", stay.name, for_update=True)
	if custody.exit_date:
		frappe.throw(_("{0} has no ongoing stay.").format(escape_html(row.prisoner)))
	custody.exit_date = row.date
	return custody.save(ignore_permissions=True).name
