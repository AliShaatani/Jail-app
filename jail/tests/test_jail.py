from unittest.mock import patch

import frappe
from werkzeug.exceptions import HTTPException
from frappe.utils import add_days, add_to_date, now_datetime, today

from jail import evaluation, movement
from jail.custody import count_completed, get_stays_on
from jail.integration import get_open_count
from jail.install import _ensure_prisoner_category, _find_existing_category
from jail.jail.report.prisoner_inventory.prisoner_inventory import execute as inventory
from jail.permissions import has_app_permission
from ratings.permissions import has_app_permission as has_ratings_permission
from ratings.ratings import evaluation as ratings_evaluation
from ratings.ratings import mobile
from ratings.ratings.report.repeated_absence.repeated_absence import execute as repeated_absence
from ratings.tests.test_evaluation import RatingsTestCase, make, make_user


class JailTestCase(RatingsTestCase):
	def setUp(self):
		super().setUp()
		self.category = frappe.db.get_single_value("Jail Settings", "prisoner_category")
		self.other_camp = make("Camp", camp_name=f"Other {self.tag}").name
		self.room = make("Jail Room", room_name="A", camp=self.camp).name
		self.room_b = make("Jail Room", room_name="B", camp=self.camp).name
		self.other_room = make("Jail Room", room_name="A", camp=self.other_camp).name
		self.manager = make_user(f"manager-{self.tag}@example.com", ["Jail Manager"])
		self.guard = make_user(f"guard-{self.tag}@example.com")
		make(
			"Instructor",
			military_number=f"G-{self.tag}",
			instructor_name="Guard",
			camp=self.camp,
			user=self.guard,
			categories=[{"category": self.category}],
		)
		self.soldier = self.soldiers[0]
		self.military = make("Prisoner", prisoner_type="Military", soldier=self.soldier, camp=self.camp).name
		self.civilian = make("Prisoner", prisoner_type="Civilian", prisoner_name="Civ", camp=self.camp).name

	def ago(self, **kw):
		return add_to_date(now_datetime(), **{key: -value for key, value in kw.items()})

	def enter(self, *prisoners, date=None, camp=None, room=None):
		rows = [{"prisoner": p, "date": str(date or now_datetime()), "room": room, "offense": "x"} for p in prisoners]
		return movement.save_movements("Entry", frappe.as_json(rows), camp or self.camp)

	def leave(self, *prisoners, date=None):
		return movement.save_movements(
			"Exit", [{"prisoner": p, "date": str(date or now_datetime())} for p in prisoners]
		)

	def status(self, custody):
		return frappe.db.get_value("Prisoner Custody", custody, "status")


class TestPrisoner(JailTestCase):
	def test_military_details_come_from_soldier(self):
		doc = frappe.get_doc("Prisoner", self.military)
		self.assertEqual((doc.prisoner_name, doc.phone), ("Soldier 1", "0911"))
		self.assertEqual(doc.category, self.category)
		soldier = frappe.get_doc("Soldier", self.soldier)
		soldier.soldier_name = "Renamed"
		soldier.save()
		self.assertEqual(frappe.db.get_value("Prisoner", self.military, "prisoner_name"), "Renamed")

	def test_one_profile_per_soldier(self):
		with self.assertRaises(frappe.ValidationError):
			make("Prisoner", prisoner_type="Military", soldier=self.soldier, camp=self.camp)
		with self.assertRaises(frappe.ValidationError):
			make("Prisoner", prisoner_type="Military", camp=self.camp)

	def test_civilians_need_no_unique_values(self):
		make("Prisoner", prisoner_type="Civilian", prisoner_name="Civ 2", camp=self.camp)
		make("Prisoner", prisoner_type="Civilian", prisoner_name="N", national_id=self.tag, camp=self.camp)
		with self.assertRaises(frappe.UniqueValidationError):
			make("Prisoner", prisoner_type="Civilian", prisoner_name="N", national_id=self.tag, camp=self.camp)

	def test_connections(self):
		soldier = frappe.get_meta("Soldier").get_dashboard_data()
		self.assertIn("Prisoner", [item for group in soldier["transactions"] for item in group["items"]])
		prisoner = frappe.get_meta("Prisoner").get_dashboard_data()
		self.assertEqual(prisoner["internal_links"]["Soldier"], "soldier")


class TestCustody(JailTestCase):
	def test_entry_exit_and_repeat(self):
		(first,) = self.enter(self.civilian, date=self.ago(days=5))
		self.assertEqual(self.status(first), "Ongoing")
		self.assertEqual(frappe.db.get_value("Prisoner", self.civilian, "custody_status"), "In Custody")
		self.leave(self.civilian, date=self.ago(days=3))
		self.assertEqual(self.status(first), "Completed")
		self.assertEqual(frappe.db.get_value("Prisoner", self.civilian, "custody_status"), "Not in Custody")
		(second,) = self.enter(self.civilian)
		self.assertEqual((self.status(first), self.status(second)), ("Completed", "Ongoing"))
		self.assertEqual(count_completed([self.civilian]), {self.civilian: 1})
		with self.assertRaises(frappe.ValidationError):
			self.enter(self.civilian)

	def test_exit_touches_only_its_own_stay(self):
		(first,) = self.enter(self.civilian, date=self.ago(days=5))
		(other,) = self.enter(self.military, date=self.ago(days=5))
		self.leave(self.civilian)
		self.assertEqual((self.status(first), self.status(other)), ("Completed", "Ongoing"))

	def test_dates(self):
		self.enter(self.civilian, date=self.ago(days=5))
		for date in (self.ago(days=6), add_to_date(now_datetime(), hours=1)):
			with self.assertRaises(frappe.ValidationError):
				self.leave(self.civilian, date=date)
		self.leave(self.civilian, date=self.ago(days=3))
		for date in (self.ago(days=4), self.ago(days=9), add_to_date(now_datetime(), hours=1)):
			with self.assertRaises(frappe.ValidationError):
				self.enter(self.civilian, date=date)
		with self.assertRaises(frappe.ValidationError):
			self.leave(self.civilian)

	def test_database_refuses_second_ongoing_stay(self):
		(custody,) = self.enter(self.civilian)
		row = frappe.get_doc("Prisoner Custody", custody).as_dict()
		copy = frappe.get_doc({**row, "name": None, "creation": None})
		copy.name = f"CUS-{self.tag}"
		frappe.db.savepoint("dup")
		with self.assertRaises(Exception) as raised:
			copy.db_insert()
		self.assertTrue(
			isinstance(raised.exception, frappe.UniqueValidationError), repr(raised.exception)
		)
		frappe.db.rollback(save_point="dup")

	def test_batch_is_all_or_nothing(self):
		third = make("Prisoner", prisoner_type="Civilian", prisoner_name="C3", camp=self.camp).name
		self.enter(third)
		before = frappe.db.count("Prisoner Custody")
		with self.assertRaises(frappe.ValidationError) as raised:
			self.enter(self.civilian, third, self.military)
		self.assertIn("Row 2", str(raised.exception))
		self.assertEqual(frappe.db.count("Prisoner Custody"), before)
		self.assertEqual(frappe.db.get_value("Prisoner", self.civilian, "custody_status"), "Not in Custody")
		with self.assertRaises(frappe.ValidationError):
			self.enter(self.civilian, self.civilian)
		self.assertEqual(len(self.enter(self.civilian, self.military)), 2)

	def test_room_must_be_in_camp(self):
		with self.assertRaises(frappe.ValidationError):
			self.enter(self.civilian, room=self.other_room)

	def test_entry_moves_prisoner_to_camp(self):
		self.enter(self.civilian, date=self.ago(days=2))
		self.leave(self.civilian, date=self.ago(days=1))
		self.enter(self.civilian, camp=self.other_camp)
		self.assertEqual(frappe.db.get_value("Prisoner", self.civilian, "camp"), self.other_camp)

	def test_clearing_exit_reopens(self):
		(custody,) = self.enter(self.civilian, date=self.ago(days=2))
		self.leave(self.civilian)
		frappe.set_user(self.manager)
		doc = frappe.get_doc("Prisoner Custody", custody)
		doc.exit_date = None
		doc.save()
		self.assertEqual(self.status(custody), "Ongoing")
		self.assertEqual(frappe.db.get_value("Prisoner", self.civilian, "custody_status"), "In Custody")

	def test_only_the_tool_creates(self):
		with self.assertRaises(frappe.PermissionError):
			make("Prisoner Custody", prisoner=self.civilian, camp=self.camp, entry_date=now_datetime())

	def test_release_day_is_free(self):
		self.enter(self.civilian, date=self.ago(days=3))
		self.leave(self.civilian, date=self.ago(days=1))
		held = [bool(get_stays_on(add_days(today(), -d), prisoners=[self.civilian])) for d in (4, 3, 2, 1, 0)]
		self.assertEqual(held, [False, True, True, False, False])

	def test_search(self):
		self.enter(self.civilian)
		frappe.set_user(self.manager)

		def found(action):
			rows = movement.search_prisoners("Prisoner", "", "name", 0, 1000, {"action": action, "camp": self.camp})
			return {row[0] for row in rows}

		self.assertIn(self.military, found("Entry"))
		self.assertNotIn(self.civilian, found("Entry"))
		self.assertEqual(found("Exit"), {self.civilian})


class TestInventory(JailTestCase):
	def test_inventory(self):
		self.enter(self.civilian, date=self.ago(days=5))
		self.leave(self.civilian, date=self.ago(days=4))
		self.enter(self.civilian, self.military, room=self.room)
		elsewhere = make("Prisoner", prisoner_type="Civilian", prisoner_name="E", camp=self.other_camp).name
		self.enter(elsewhere, camp=self.other_camp)
		frappe.set_user(self.guard)
		# The guard asks for another camp, and still gets their own.
		_columns, rows, _m, _c, summary = inventory({"camp": self.other_camp})
		self.assertEqual([r.prisoner for r in rows], [self.military, self.civilian])
		self.assertEqual([r.previous_entries for r in rows], [0, 1])
		self.assertEqual([s["value"] for s in summary], [1, 1, 2])
		frappe.set_user(self.manager)
		self.assertEqual([r.prisoner for r in inventory({"camp": self.other_camp})[1]], [elsewhere])


class TestRatingsRoster(JailTestCase):
	def save_soldiers(self, template, **extra):
		return self.save(
			template,
			[
				# The client claims Present with scores; the server knows better.
				{"soldier": self.soldiers[0], "status": "Present", "item_scores": self.scores(template, 20, 30)},
				{"soldier": self.soldiers[1], "status": "Present", "item_scores": self.scores(template, 10, 15)},
			],
			**extra,
		)

	def test_jailed_soldier_is_neither_scored_nor_absent(self):
		self.enter(self.military)
		template = self.make_template()
		frappe.set_user(self.user)
		data = ratings_evaluation.get_entry_data(template.name, "Soldier", [self.alsiriya])
		self.assertEqual(data["excused_count"], 1)
		result = self.save_soldiers(template)
		self.assertEqual(result["final_percentage"], 50)
		log = self.logs(result["name"])[self.soldier]
		self.assertEqual((log.status, log.total_score, log.percentage), ("In Jail", 0, 0))
		session = frappe.get_doc("Evaluation Session", result["name"])
		self.assertEqual(
			(session.total_strength, session.present_count, session.absent_count, session.excused_count), (2, 1, 0, 1)
		)
		self.assertNotIn(self.soldier, [row.soldier for row in repeated_absence()[1]])

	def test_group_counts(self):
		self.enter(self.military)
		template = self.make_template("Group")
		frappe.set_user(self.user)
		result = self.save(
			template,
			[{"soldier": s, "status": "Present"} for s in self.soldiers],
			group_scores=self.scores(template, 20, 30),
		)
		log = frappe.get_doc("Group Evaluation Log", result["group_result"])
		self.assertEqual((log.total_strength, log.present_count, log.absent_count, log.excused_count), (2, 1, 0, 1))

	def test_released_soldier_is_evaluated_again(self):
		self.enter(self.military, date=self.ago(days=2))
		self.leave(self.military)
		template = self.make_template()
		frappe.set_user(self.user)
		result = self.save_soldiers(template)
		self.assertEqual(self.logs(result["name"])[self.soldier].status, "Present")

	def test_status_cannot_be_invented(self):
		template = self.make_template()
		frappe.set_user(self.user)
		with self.assertRaises(frappe.ValidationError):
			self.save(
				template,
				[
					{"soldier": self.soldiers[0], "status": "In Jail"},
					{"soldier": self.soldiers[1], "status": "Absent"},
				],
			)

	def test_soldier_cannot_take_prisoner_category(self):
		doc = frappe.get_doc("Soldier", self.soldier)
		doc.category = self.category
		with self.assertRaises(frappe.ValidationError):
			doc.save()


class TestPrisonerEvaluation(JailTestCase):
	def setUp(self):
		super().setUp()
		self.enter(self.military, date=self.ago(days=1), room=self.room)
		self.enter(self.civilian, date=self.ago(days=1), room=self.room_b)
		self.before = self.soldier_log_counts()

	def soldier_log_counts(self):
		return [
			frappe.db.count(dt) for dt in ("Evaluation Session", "Soldier Evaluation Log", "Group Evaluation Log")
		]

	def template(self, **kw):
		return self.make_template(categories=(self.category,), **kw)

	def evaluate(self, template, attendees=(), **extra):
		return evaluation.save_evaluation(
			frappe.as_json(
				{
					"evaluation_template": template.name,
					"category": self.category,
					"camp": self.camp,
					"date": today(),
					"attendees": list(attendees),
					**extra,
				}
			)
		)

	def present(self, prisoner, *scores, template=None):
		return {
			"prisoner": prisoner,
			"status": "Present",
			"item_scores": self.scores(template, *scores) if scores else [],
		}

	def test_jail_instructors_use_the_mobile_app(self):
		# A prisoner evaluator saved with only a phone gets a phone account, like a soldier evaluator.
		doc = make(
			"Instructor", military_number=f"P-{self.tag}", instructor_name="P", camp=self.camp,
			phone="0910001234", categories=[{"category": self.category}],
		)
		self.assertTrue(doc.user.endswith("@instructor.invalid"))
		self.assertEqual(mobile.find_user(doc.name), doc.user)
		frappe.set_user(doc.user)
		self.assertEqual(mobile.get_profile().kinds, ["Prisoner"])

		def request(path):
			# Only for this check: saving below must not see a web request (it would start a new snapshot).
			with patch.object(frappe.local, "request", frappe._dict(path=path), create=True), patch.object(frappe.local, "form_dict", frappe._dict()):
				mobile.restrict_phone_accounts()

		# Evaluating waits for the first password to be changed; the site stays closed.
		with self.assertRaises(frappe.PermissionError):
			request("/api/method/jail.evaluation.get_home")
		mobile.change_password("Chosen-pass-77")
		request("/api/method/jail.evaluation.get_home")
		for path in ("/api/method/jail.movement.save_movements", "/api/resource/Prisoner"):
			with self.assertRaises(frappe.PermissionError):
				request(path)
		with self.assertRaises(HTTPException):
			request("/desk")

		# What the app saves shows in its records, with the camp and the prisoners.
		template = self.template()
		saved = self.evaluate(template, [self.present(self.military, 10, 20, template=template), {"prisoner": self.civilian, "status": "Absent", "item_scores": []}])
		(row,) = mobile.get_records()["records"]
		self.assertEqual((row.name, row.units), (saved["name"], [self.camp]))
		record = mobile.get_record(saved["name"])
		self.assertEqual({a["person"] for a in record["attendees"]}, {self.military, self.civilian})
		self.assertEqual(record["units"], [self.camp])

	def test_individual_is_isolated_from_soldiers(self):
		template = self.template()
		frappe.set_user(self.guard)
		result = self.evaluate(
			template,
			[
				self.present(self.military, 10, 15, template=template),
				{"prisoner": self.civilian, "status": "Absent"},
			],
		)
		self.assertEqual(result["results"], 2)
		log = frappe.get_doc("Prisoner Evaluation Log", {"session": result["name"], "prisoner": self.military})
		self.assertEqual((log.percentage, log.total_score, log.room, len(log.items)), (50, 25, self.room, 2))
		self.assertEqual(self.soldier_log_counts(), self.before)
		with self.assertRaises(frappe.ValidationError):
			self.evaluate(template, [self.present(self.military, 1, 1, template=template)])

	def test_new_arrival_is_evaluated_after_the_others(self):
		template = self.template()
		frappe.set_user(self.guard)
		self.evaluate(
			template,
			[self.present(p, 10, 15, template=template) for p in (self.military, self.civilian)],
		)
		frappe.set_user("Administrator")
		late = make("Prisoner", prisoner_type="Civilian", prisoner_name="Late", camp=self.camp).name
		self.enter(late)
		frappe.set_user(self.guard)
		data = evaluation.get_entry_data(template.name, self.category, self.camp)
		self.assertEqual([p.name for p in data["prisoners"]], [late])
		self.evaluate(template, [self.present(late, 10, 15, template=template)])

	def test_group_full_jail_and_rooms(self):
		full, rooms = self.template(evaluation_type="Group"), self.template(evaluation_type="Group")
		frappe.set_user(self.guard)
		result = self.evaluate(
			full,
			[self.present(self.military), {"prisoner": self.civilian, "status": "Absent"}],
			group_scores=self.scores(full, 20, 20),
		)
		log = frappe.get_doc("Prisoner Group Evaluation Log", result["group_result"])
		self.assertEqual(
			(log.scope, log.total_strength, log.present_count, log.absent_count, log.percentage),
			("Full Jail", 2, 1, 1, 80),
		)
		result = self.evaluate(
			rooms,
			[self.present(self.military)],
			scope="Selected Rooms",
			rooms=[self.room],
			group_scores=self.scores(rooms, 10, 15),
		)
		log = frappe.get_doc("Prisoner Group Evaluation Log", result["group_result"])
		self.assertEqual((log.total_strength, [r.room for r in log.rooms]), (1, [self.room]))
		with self.assertRaises(frappe.ValidationError):
			self.evaluate(
				rooms, [], scope="Selected Rooms", rooms=[self.other_room], group_scores=self.scores(rooms, 1, 1)
			)

	def test_count_only(self):
		template = self.template(evaluation_type="Group", mode="Count Only")
		frappe.set_user(self.guard)
		scores = self.scores(template, 20, 30)
		room = lambda r: {"scope": "Selected Rooms", "rooms": [r], "total_strength": 5, "absent_count": 1, "group_scores": scores}
		result = self.evaluate(template, **room(self.room))
		log = frappe.get_doc("Prisoner Group Evaluation Log", result["group_result"])
		self.assertEqual((log.present_count, log.percentage, result["results"]), (4, 100, 0))
		self.evaluate(template, **room(self.room_b))
		with self.assertRaises(frappe.ValidationError):
			self.evaluate(template, **room(self.room))
		with self.assertRaises(frappe.ValidationError):
			self.evaluate(template, total_strength=5, absent_count=1, group_scores=scores)
		with self.assertRaises(frappe.ValidationError):
			self.evaluate(template, date=add_days(today(), -1), total_strength=1, absent_count=2, group_scores=scores)

	def test_templates_stay_on_their_side(self):
		prison, army = self.template(), self.make_template()
		frappe.set_user(self.guard)
		names = [t.name for t in evaluation.get_home()["templates"]]
		self.assertIn(prison.name, names)
		self.assertNotIn(army.name, names)
		with self.assertRaises(frappe.PermissionError):
			ratings_evaluation.get_entry_data(prison.name, self.category, [self.alsiriya])
		frappe.set_user(self.user)
		self.assertNotIn(prison.name, [t.name for t in ratings_evaluation.get_home_data()["templates"]])
		self.assertFalse(frappe.get_list("Evaluation Template", filters={"name": prison.name}))
		with self.assertRaises(frappe.PermissionError):
			evaluation.get_home()
		frappe.set_user("Administrator")
		self.assertNotIn(prison.name, [t.name for t in ratings_evaluation.get_home_data()["templates"]])
		with self.assertRaises(frappe.ValidationError):
			self.make_template(categories=("Soldier", self.category))

	def test_cancel_removes_results(self):
		template = self.template()
		result = self.evaluate(
			template, [self.present(p, 1, 1, template=template) for p in (self.military, self.civilian)]
		)
		frappe.get_doc("Prisoner Evaluation Session", result["name"]).cancel()
		self.assertFalse(frappe.db.count("Prisoner Evaluation Log", {"session": result["name"]}))

	def test_category_can_be_renamed(self):
		template = self.template()
		new = f"Inmate {self.tag}"
		frappe.rename_doc("Evaluation Category", self.category, new, force=True)
		self.assertEqual(frappe.db.get_single_value("Jail Settings", "prisoner_category"), new)
		self.category = new
		frappe.set_user(self.guard)
		self.evaluate(template, [self.present(p, 1, 1, template=template) for p in (self.military, self.civilian)])


class TestPermissions(JailTestCase):
	def test_roles(self):
		roles = lambda user: set(frappe.get_roles(user))
		self.assertIn("Jail Instructor", roles(self.guard))
		self.assertNotIn("Ratings Instructor", roles(self.guard))
		self.assertIn("Ratings Instructor", roles(self.user))
		self.assertNotIn("Jail Instructor", roles(self.user))
		self.assertIn("Ratings Directory Reader", roles(self.manager))

	def test_tiles(self):
		for user, jail, ratings in ((self.guard, True, False), (self.manager, True, False), (self.user, False, True)):
			frappe.set_user(user)
			self.assertEqual((has_app_permission(), has_ratings_permission()), (jail, ratings), user)

	def test_instructor_is_locked_to_camp(self):
		other = make("Prisoner", prisoner_type="Civilian", prisoner_name="O", camp=self.other_camp).name
		self.enter(other, camp=self.other_camp)
		self.enter(self.civilian)
		frappe.set_user(self.guard)
		self.assertEqual(
			set(frappe.get_list("Prisoner", pluck="name")), {self.military, self.civilian}
		)
		self.assertEqual(frappe.get_list("Prisoner Custody", pluck="prisoner"), [self.civilian])
		self.assertFalse(frappe.has_permission("Prisoner", "read", other))
		self.assertFalse(frappe.has_permission("Prisoner", "write", self.civilian))
		for call in (
			lambda: self.enter(self.military),
			lambda: self.leave(self.civilian),
			lambda: movement.get_ongoing_stay(self.civilian),
			lambda: evaluation.check_access(
				evaluation.get_evaluator(),
				self.make_template(categories=(self.category,)),
				self.category,
				self.other_camp,
			),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_sensitive_fields(self):
		for user, visible in ((self.guard, False), (self.manager, True)):
			frappe.set_user(user)
			doc = frappe.get_doc("Prisoner", self.military)
			doc.apply_fieldlevel_read_permissions()
			self.assertEqual(bool(doc.get("phone")), visible, user)

	def test_manager_works_without_being_an_instructor(self):
		frappe.set_user(self.manager)
		self.assertTrue(frappe.has_permission("Soldier", "read", self.soldier))
		self.assertIn(self.soldier, frappe.get_list("Soldier", pluck="name"))
		self.assertIn(self.camp, frappe.get_list("Camp", pluck="name"))
		self.assertFalse(frappe.has_permission("Soldier", "write", self.soldier))
		doc = frappe.get_doc(
			{"doctype": "Prisoner", "prisoner_type": "Military", "soldier": self.soldiers[1], "camp": self.camp}
		).insert()
		self.enter(doc.name)
		self.leave(doc.name)

	def test_soldier_instructor_sees_nothing(self):
		frappe.set_user(self.user)
		self.assertFalse(frappe.has_permission("Prisoner", "read"))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list("Prisoner Custody")

	def test_losing_the_role(self):
		user = frappe.get_doc("User", self.manager)
		user.roles = [row for row in user.roles if row.role != "Jail Manager"]
		user.save()
		self.assertNotIn("Ratings Directory Reader", frappe.get_roles(self.manager))


class TestInstall(JailTestCase):
	def test_existing_arabic_category_is_reused(self):
		frappe.db.set_single_value("Jail Settings", "prisoner_category", None)
		frappe.rename_doc("Evaluation Category", self.category, f"Old {self.tag}", force=True)
		frappe.db.set_single_value("Jail Settings", "prisoner_category", None)
		if not frappe.db.exists("Evaluation Category", "سجين"):
			make("Evaluation Category", category="سجين")
		self.assertEqual(_find_existing_category(), "سجين")
		_ensure_prisoner_category()
		self.assertEqual(frappe.db.get_single_value("Jail Settings", "prisoner_category"), "سجين")
		self.assertEqual(frappe.db.get_value("Evaluation Category", "سجين", "subject_doctype"), "Prisoner")


class TestIsolation(JailTestCase):
	def test_ratings_manager_cannot_change_who_evaluates_prisoners(self):
		manager = make_user(f"rm-{self.tag}@example.com", ["Ratings Manager"])
		frappe.set_user(manager)
		soldier_instructor = frappe.get_doc("Instructor", self.instructor)
		soldier_instructor.phone = "0911"
		soldier_instructor.save()
		soldier_instructor.append("categories", {"category": self.category})
		guard = frappe.get_doc("Instructor", {"user": self.guard})
		guard.user = manager
		new = frappe.get_doc(
			{
				"doctype": "Instructor",
				"military_number": f"N-{self.tag}",
				"instructor_name": "N",
				"camp": self.camp,
				"user": manager,
				"categories": [{"category": self.category}],
			}
		)
		for save in (soldier_instructor.save, guard.save, new.insert, guard.delete):
			with self.assertRaises(frappe.PermissionError):
				save()

	def test_category_in_use_keeps_its_subject(self):
		category = frappe.get_doc("Evaluation Category", self.category)
		category.subject_doctype = "Soldier"
		with self.assertRaises(frappe.ValidationError):
			category.save()

	def test_jailed_soldier_cannot_be_swapped(self):
		self.enter(self.military)
		for field, value in (("prisoner_type", "Civilian"), ("soldier", self.soldiers[1])):
			prisoner = frappe.get_doc("Prisoner", self.military)
			prisoner.set(field, value)
			with self.assertRaises(frappe.ValidationError):
				prisoner.save()
		civilian = frappe.get_doc("Prisoner", self.civilian)
		civilian.soldier = ""
		civilian.save()

	def test_only_system_managers_change_the_category(self):
		other = make("Evaluation Category", category=f"P {self.tag}", subject_doctype="Prisoner").name
		frappe.set_user(self.manager)
		prisoner = frappe.get_doc("Prisoner", self.civilian)
		prisoner.category = other
		prisoner.save()
		self.assertEqual(prisoner.category, self.category)

	def test_stay_keeps_covering_its_evaluations(self):
		(stay,) = self.enter(self.civilian, date=self.ago(days=5))
		make_log = frappe.get_doc(
			{
				"doctype": "Prisoner Evaluation Log",
				"prisoner": self.civilian,
				"custody": stay,
				"date": add_days(today(), -3),
			}
		)
		make_log.flags.jail_generated = True
		make_log.insert(ignore_permissions=True, ignore_mandatory=True, ignore_links=True)
		custody = frappe.get_doc("Prisoner Custody", stay)
		custody.entry_date = self.ago(days=1)
		with self.assertRaises(frappe.ValidationError):
			custody.save()

	def test_bad_input_is_reported(self):
		for rows in ("{", '{"a": 1}', '["x"]', frappe.as_json([{"prisoner": self.civilian, "date": "abc"}])):
			with self.assertRaises(frappe.ValidationError):
				movement.save_movements("Entry", rows, self.camp)
		with self.assertRaises(frappe.ValidationError):
			self.enter(self.civilian, date="1900-01-01")

	def test_guard_gets_nothing_from_ratings(self):
		frappe.set_user(self.guard)
		with self.assertRaises(frappe.PermissionError):
			ratings_evaluation.get_home_data()

	def test_soldier_page_does_not_reveal_prisoner(self):
		counted = lambda: {row["doctype"] for row in get_open_count("Soldier", self.soldier)["count"]["external_links_found"]}
		self.assertIn("Prisoner", counted())
		frappe.set_user(self.user)
		self.assertNotIn("Prisoner", counted())
