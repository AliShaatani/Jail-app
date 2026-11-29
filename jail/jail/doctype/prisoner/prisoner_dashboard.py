from frappe import _


def get_data():
	return {
		"fieldname": "prisoner",
		"internal_links": {"Soldier": "soldier"},
		"transactions": [
			{"label": _("Custody"), "items": ["Prisoner Custody"]},
			{"label": _("Evaluation"), "items": ["Prisoner Evaluation Log"]},
			{"label": _("Ratings"), "items": ["Soldier"]},
		],
	}
