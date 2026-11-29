import frappe
from frappe import _
from frappe.model.document import Document


class PrisonerGroupEvaluationLog(Document):
	def validate(self):
		self.only_generated()

	def on_trash(self):
		self.only_generated()

	def only_generated(self):
		if not self.flags.get("jail_generated"):
			frappe.throw(_("Evaluation results are maintained by submitted sessions."), frappe.PermissionError)
