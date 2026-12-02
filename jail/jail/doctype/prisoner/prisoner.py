import frappe
from frappe import _
from frappe.model.document import Document

from jail.custody import get_ongoing
from jail.integration import get_soldier_values
from jail.permissions import SUBJECT_DOCTYPE, is_system_manager, only_managers
from ratings.ratings.roster import get_categories

# The type that must be linked to a Soldier.
MILITARY = "Military"


class Prisoner(Document):
	def validate(self):
		self.set_category()
		self.validate_soldier()
		self.prisoner_name = (self.prisoner_name or "").strip()
		self.national_id = (self.national_id or "").strip()
		self.validate_camp()
		self.set_custody_status()

	def set_category(self):
		# Read-only on the form; the server must not accept it either.
		if not is_system_manager():
			before = self.get_doc_before_save()
			self.category = before.category if before else None
		if not self.category:
			self.category = frappe.db.get_single_value("Jail Settings", "prisoner_category")
		if self.category not in get_categories(SUBJECT_DOCTYPE):
			frappe.throw(_("Set the Prisoner Category in Jail Settings first."))

	def validate_soldier(self):
		before = self.get_doc_before_save()
		if (
			before
			and (before.prisoner_type, before.soldier or None) != (self.prisoner_type, self.soldier or None)
			and frappe.db.exists("Prisoner Custody", {"prisoner": self.name})
		):
			frappe.throw(_("The type and soldier of a prisoner with custody records cannot be changed."))
		if self.prisoner_type != MILITARY:
			self.soldier = None
			self.military_number = None
			return
		if not self.soldier:
			frappe.throw(_("Select the Soldier of a military prisoner."))
		existing = frappe.db.get_value("Prisoner", {"soldier": self.soldier, "name": ["!=", self.name]})
		if existing:
			frappe.throw(_("This soldier already has the prisoner profile {0}.").format(existing))
		self.update(get_soldier_values(self.soldier))

	def validate_camp(self):
		"""While in custody the camp is the one of the stay; it only moves with a new entry."""
		if self.is_new():
			return
		stay = get_ongoing([self.name]).get(self.name)
		if stay and self.camp != stay.camp:
			frappe.throw(_("The camp cannot be changed while the prisoner is in custody."))

	def set_custody_status(self):
		ongoing = not self.is_new() and get_ongoing([self.name])
		self.custody_status = "In Custody" if ongoing else "Not in Custody"


@frappe.whitelist()
def get_soldier_details(soldier):
	only_managers()
	return get_soldier_values(soldier)
