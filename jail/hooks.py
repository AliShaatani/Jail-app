app_name = "jail"
app_title = "Jail"
app_publisher = "Jail"
app_description = "Prisoner custody and evaluation"
app_email = "support@example.com"
app_license = "MIT"
app_home = "/desk/jail"
required_apps = ["AliShaatani/ratings"]

before_install = "jail.install.before_install"
after_install = "jail.install.after_install"
after_migrate = "jail.install.after_migrate"

add_to_apps_screen = [
	{
		"name": "jail",
		"logo": "/assets/jail/images/jail.svg",
		"title": "Jail",
		"route": "/desk/jail",
		"has_permission": "jail.permissions.has_app_permission",
	}
]

# Ratings asks other apps which soldiers are excused from an evaluation.
ratings_roster_status = ["jail.integration.get_roster_statuses"]

ratings_instructor_roles = {"Prisoner": "Jail Instructor"}
ratings_session_doctypes = ["Prisoner Evaluation Session"]
# Evaluating prisoners from the instructors' mobile app.
ratings_mobile_methods = [f"jail.evaluation.{name}" for name in ("get_home", "get_entry_data", "save_evaluation")]

# The Soldier page counts its Prisoner profile, which only jail users may know about.
override_whitelisted_methods = {
	"frappe.desk.notifications.get_open_count": "jail.integration.get_open_count",
}

override_doctype_dashboards = {
	"Soldier": "jail.integration.get_soldier_dashboard",
}

doc_events = {
	"Soldier": {
		"on_update": "jail.integration.sync_prisoner_from_soldier",
		"after_rename": "jail.integration.sync_prisoner_from_soldier",
	},
	"Instructor": {
		"validate": "jail.integration.protect_prisoner_categories",
		"on_trash": "jail.integration.protect_prisoner_categories",
	},
	"User": {"validate": "jail.integration.sync_directory_role"},
}

permission_query_conditions = {
	"Jail Room": "jail.permissions.get_room_query",
	"Prisoner": "jail.permissions.get_prisoner_query",
	"Prisoner Custody": "jail.permissions.get_custody_query",
	"Prisoner Evaluation Session": "jail.permissions.get_session_query",
	"Prisoner Evaluation Log": "jail.permissions.get_log_query",
	"Prisoner Group Evaluation Log": "jail.permissions.get_group_log_query",
}

has_permission = {
	"Jail Room": "jail.permissions.has_camp_permission",
	"Prisoner": "jail.permissions.has_category_permission",
	"Prisoner Custody": "jail.permissions.has_camp_permission",
	"Prisoner Evaluation Session": "jail.permissions.has_category_permission",
	"Prisoner Evaluation Log": "jail.permissions.has_category_permission",
	"Prisoner Group Evaluation Log": "jail.permissions.has_category_permission",
}
