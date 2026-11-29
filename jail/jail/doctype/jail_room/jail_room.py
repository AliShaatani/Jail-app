import frappe
from frappe import _
from frappe.model.document import Document


class JailRoom(Document):
	def validate(self):
		self.room_name = (self.room_name or "").strip()
		if frappe.db.exists(
			"Jail Room", {"camp": self.camp, "room_name": self.room_name, "name": ["!=", self.name]}
		):
			frappe.throw(_("Room {0} already exists in this camp.").format(self.room_name))
		if self.has_value_changed("camp") and frappe.db.exists("Prisoner Custody", {"room": self.name}):
			frappe.throw(_("The camp of a room with custody records cannot be changed."))


def on_doctype_update():
	frappe.db.add_unique("Jail Room", ["camp", "room_name"])
