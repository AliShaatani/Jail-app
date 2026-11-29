"""The one definition of who is in custody, used by every screen and by Ratings."""

import frappe
from frappe.utils import add_days, get_datetime, getdate


def get_stays_on(date, camp=None, rooms=None, prisoners=None):
	"""Stays covering `date`: entered on or before it and not released by the end of it.

	The release day therefore counts as free.
	"""
	next_day = get_datetime(add_days(getdate(date), 1))
	filters = [["entry_date", "<", next_day]]
	if camp:
		filters.append(["camp", "=", camp])
	if rooms:
		filters.append(["room", "in", rooms])
	if prisoners is not None:
		filters.append(["prisoner", "in", list(prisoners) or [""]])
	stays = frappe.get_all(
		"Prisoner Custody",
		filters=filters,
		fields=["name", "prisoner", "camp", "room", "entry_date", "exit_date"],
		order_by="entry_date",
	)
	return [stay for stay in stays if not stay.exit_date or get_datetime(stay.exit_date) >= next_day]


def get_ongoing(prisoners):
	"""{prisoner: ongoing stay}"""
	return {
		stay.prisoner: stay
		for stay in frappe.get_all(
			"Prisoner Custody",
			filters={"prisoner": ["in", list(prisoners) or [""]], "status": "Ongoing"},
			fields=["name", "prisoner", "camp", "room", "entry_date"],
		)
	}


def count_completed(prisoners):
	"""{prisoner: number of completed stays}, in any camp."""
	counts = {}
	for prisoner in frappe.get_all(
		"Prisoner Custody",
		filters={"prisoner": ["in", list(prisoners) or [""]], "status": "Completed"},
		pluck="prisoner",
	):
		counts[prisoner] = counts.get(prisoner, 0) + 1
	return counts
