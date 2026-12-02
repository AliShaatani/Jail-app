import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, format_datetime, get_datetime, getdate, now_datetime

# Browser clocks run slightly ahead of the server; "now" must not be refused as a future date.
from ratings.ratings.scoring import EARLIEST_DATE

CLOCK_TOLERANCE_MINUTES = 5


class PrisonerCustody(Document):
	"""One imprisonment, from entry to exit. Status follows the exit date."""

	def validate(self):
		if self.is_new() and not self.flags.jail_tool:
			frappe.throw(_("Record entries with the Prisoner Entry / Exit tool."), frappe.PermissionError)
		# Serialise movements of one prisoner, so two users cannot pass these checks together.
		prisoner = frappe.db.get_value(
			"Prisoner", self.prisoner, ["prisoner_name", "prisoner_type"], as_dict=True, for_update=True
		)
		if self.is_new():
			self.prisoner_name = prisoner.prisoner_name
			self.prisoner_type = prisoner.prisoner_type
		self.validate_room()
		self.validate_dates()
		self.validate_overlap()
		self.validate_evaluations()
		self.status = "Completed" if self.exit_date else "Ongoing"
		# Unique column: the database itself refuses a second ongoing stay. Empty is stored as NULL.
		self.active_prisoner = None if self.exit_date else self.prisoner

	def validate_room(self):
		if self.room and frappe.db.get_value("Jail Room", self.room, "camp") != self.camp:
			frappe.throw(_("Room {0} is not in camp {1}.").format(self.room, self.camp))

	def validate_dates(self):
		latest = add_to_date(now_datetime(), minutes=CLOCK_TOLERANCE_MINUTES)
		for fieldname in ("entry_date", "exit_date"):
			value = self.get(fieldname)
			if value and getdate(value) < getdate(EARLIEST_DATE):
				frappe.throw(_("{0} is too old.").format(_(self.meta.get_label(fieldname))))
			if value and get_datetime(value) > latest:
				frappe.throw(_("{0} cannot be in the future.").format(_(self.meta.get_label(fieldname))))
		if self.exit_date and get_datetime(self.exit_date) < get_datetime(self.entry_date):
			frappe.throw(_("Exit Date cannot be before Entry Date."))

	def validate_overlap(self):
		start = get_datetime(self.entry_date)
		end = get_datetime(self.exit_date) if self.exit_date else None
		for stay in frappe.get_all(
			"Prisoner Custody",
			filters={"prisoner": self.prisoner, "name": ["!=", self.name or ""]},
			fields=["name", "entry_date", "exit_date"],
		):
			if not stay.exit_date and not end:
				frappe.throw(
					_("{0} already has an ongoing stay ({1}). Record the exit first.").format(
						self.prisoner_name, stay.name
					)
				)
			if (not end or stay.entry_date < end) and (not stay.exit_date or stay.exit_date > start):
				frappe.throw(
					_("{0}: these dates overlap stay {1} ({2} to {3}).").format(
						self.prisoner_name,
						stay.name,
						format_datetime(stay.entry_date),
						format_datetime(stay.exit_date) if stay.exit_date else _("Ongoing"),
					)
				)

	def validate_evaluations(self):
		"""A stay must keep covering the days its prisoner was evaluated on."""
		if self.is_new():
			return
		days = frappe.get_all("Prisoner Evaluation Log", filters={"custody": self.name}, pluck="date")
		if any(
			getdate(day) < getdate(self.entry_date) or (self.exit_date and getdate(day) > getdate(self.exit_date))
			for day in days
		):
			frappe.throw(_("The prisoner was evaluated on days outside these dates."))

	def on_update(self):
		update_prisoner(self.prisoner)
		self.warn_about_soldier()

	def warn_about_soldier(self):
		soldier = frappe.db.get_value("Prisoner", self.prisoner, "soldier")
		if not soldier:
			return
		if frappe.db.get_value("Soldier", soldier, "camp") != self.camp:
			self.warn(_("{0} is a soldier of another camp.").format(self.prisoner_name))
		filters = [["soldier", "=", soldier], ["status", "=", "Present"], ["date", ">=", getdate(self.entry_date)]]
		if self.exit_date:
			filters.append(["date", "<", getdate(self.exit_date)])
		if frappe.get_all("Soldier Evaluation Log", filters=filters, limit=1):
			self.warn(_("{0} has soldier evaluations as Present during this stay.").format(self.prisoner_name))

	def warn(self, message):
		frappe.msgprint(message, indicator="orange", alert=True)

	def after_delete(self):
		update_prisoner(self.prisoner)


def update_prisoner(prisoner):
	"""The profile shows the latest stay: its camp, and whether it is ongoing."""
	latest = frappe.get_all(
		"Prisoner Custody",
		filters={"prisoner": prisoner},
		fields=["camp", "status"],
		order_by="entry_date desc, creation desc",
		limit=1,
	)
	values = {"custody_status": "Not in Custody"}
	if latest:
		values["camp"] = latest[0].camp
		if latest[0].status == "Ongoing":
			values["custody_status"] = "In Custody"
	frappe.db.set_value("Prisoner", prisoner, values)
