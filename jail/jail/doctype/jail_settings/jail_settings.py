import frappe
from frappe import _
from frappe.model.document import Document

from jail.permissions import SUBJECT_DOCTYPE
from ratings.ratings.roster import get_categories


class JailSettings(Document):
	def validate(self):
		if self.prisoner_category not in get_categories(SUBJECT_DOCTYPE):
			frappe.throw(_("Select a category that evaluates prisoners."))
