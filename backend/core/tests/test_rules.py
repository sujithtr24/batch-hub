from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import (
    AttendanceRecord, Batch, Course, Enrollment, Exam, Holiday, MonthlyOverride, Profile, Student,
    SyllabusTemplateItem,
)
from core.services import RuleError, auto_status, batch_report, split_batch, transfer_student


def make(batch, name, days, month=11):
    s = Student.objects.create(name=name, email=f"{name.lower().replace(' ', '')}@x.com")
    e = Enrollment.objects.create(student=s, batch=batch)
    for i, st in enumerate(days, 1):
        AttendanceRecord.objects.create(enrollment=e, date=date(2026, month, i), status=st)
    return e


def user(name, role="faculty"):
    u = User.objects.create_user(name, password="pw12345678")
    Profile.objects.create(user=u, role=role)
    return u


def client_for(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


class RuleTests(TestCase):
    def setUp(self):
        self.b = Batch.objects.create(code="T1")

    def test_threshold(self):
        self.assertEqual(auto_status(Decimal("60.01")), "Completed")
        self.assertEqual(auto_status(Decimal("60")), "Att. Short")
        self.assertEqual(auto_status(Decimal("59")), "Att. Short")
        self.assertEqual(auto_status(None), "")

    def test_late_counts_as_present_and_overall_is_pooled(self):
        e = make(self.b, "A", ["P", "L", "A", "P"])
        for i in range(1, 7):
            AttendanceRecord.objects.create(enrollment=e, date=date(2026, 12, i), status="A")
        row = batch_report(self.b)["rows"][0]
        self.assertEqual(row["months"][0]["percentage"], Decimal("75.00"))
        self.assertEqual(row["months"][1]["status"], "Att. Short")
        self.assertEqual(row["overall_percentage"], Decimal("30.00"))  # 3/10, not mean(75, 0)

    def test_manual_override_wins(self):
        e = make(self.b, "B", ["P"] * 5)
        MonthlyOverride.objects.create(enrollment=e, year=2026, month=11, status="Transfer")
        self.assertEqual(batch_report(self.b)["rows"][0]["months"][0]["status"], "Transfer")


class SplitTransferTests(TestCase):
    def setUp(self):
        self.f1, self.f2 = user("f1"), user("f2")
        self.course = Course.objects.create(name="DSML", duration_months=5)
        SyllabusTemplateItem.objects.create(course=self.course, order=1, session_no=1, title="Intro")
        SyllabusTemplateItem.objects.create(course=self.course, order=2, session_no=2, title="NumPy")
        self.parent = Batch.objects.create(code="CAM26-42", faculty=self.f1, slot_no=2)
        self.dsml = make(self.parent, "Dsml Student", ["P", "P", "A", "P"])
        self.fsd = make(self.parent, "Fsd Student", ["P", "P", "P", "P"])

    def test_split_keeps_history_and_parent_keeps_rest(self):
        child = split_batch(self.parent, "CAM26-98", self.course, self.f2, 1, [self.dsml.id], date(2026, 12, 1))
        new = child.enrollments.get()
        self.assertEqual(new.student, self.dsml.student)
        self.assertTrue(new.carry_over)
        # old enrollment closed, parent keeps the other student
        self.dsml.refresh_from_db()
        self.assertFalse(self.dsml.is_active)
        self.assertEqual(self.dsml.end_reason, "split")
        self.assertEqual(list(self.parent.enrollments.filter(is_active=True)), [self.fsd])
        # previous attendance is part of the new batch's report (3/4 = 75%)
        row = batch_report(child)["rows"][0]
        self.assertEqual(row["overall_percentage"], Decimal("75.00"))
        # independent syllabus copy
        self.assertEqual(child.syllabus.count(), 2)
        self.assertEqual(self.parent.syllabus.count(), 0)

    def test_split_syllabus_marks_already_covered_sessions_done(self):
        from core.models import SyllabusItem
        SyllabusItem.objects.create(batch=self.parent, order=1, session_no=1, title="Intro", status="completed")
        child = split_batch(self.parent, "CAM26-98", self.course, self.f2, 1, [self.dsml.id])
        self.assertEqual(child.syllabus.get(session_no=1).status, "completed")
        self.assertEqual(child.syllabus.get(session_no=2).status, "pending")

    def test_split_rejects_slot_clash_and_foreign_students(self):
        Batch.objects.create(code="X", faculty=self.f2, slot_no=1)
        with self.assertRaises(RuleError):
            split_batch(self.parent, "CAM26-98", self.course, self.f2, 1, [self.dsml.id])
        other = make(Batch.objects.create(code="Y"), "Other", [])
        with self.assertRaises(RuleError):
            split_batch(self.parent, "CAM26-99", self.course, self.f2, 3, [other.id])
        self.assertFalse(Batch.objects.filter(code__in=["CAM26-98", "CAM26-99"]).exists())

    def test_transfer_does_not_carry_attendance(self):
        target = Batch.objects.create(code="CAM26-50")
        new = transfer_student(self.dsml, target, date(2026, 12, 2))
        self.assertFalse(new.carry_over)
        self.assertEqual(batch_report(target)["rows"][0]["overall_percentage"], None)
        # old record stays on file
        self.assertEqual(self.dsml.attendance.count(), 4)
        self.dsml.refresh_from_db()
        self.assertEqual(self.dsml.end_reason, "transfer")
        self.assertTrue(MonthlyOverride.objects.filter(enrollment=self.dsml, month=12, status="Transfer").exists())

    def test_one_active_batch_per_faculty_per_slot(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Batch.objects.create(code="DUP", faculty=self.f1, slot_no=2)


class ApiTests(TestCase):
    def setUp(self):
        self.lead, self.f1, self.f2 = user("lead", "lead"), user("f1"), user("f2")
        self.b1 = Batch.objects.create(code="B1", faculty=self.f1, slot_no=1)
        self.b2 = Batch.objects.create(code="B2", faculty=self.f2, slot_no=1)
        self.e1 = make(self.b1, "One", [])
        self.e2 = make(self.b1, "Two", [])
        self.c1, self.c2, self.cl = client_for(self.f1), client_for(self.f2), client_for(self.lead)

    def test_requires_auth(self):
        self.assertEqual(APIClient().get("/api/batches/").status_code, 401)

    def test_faculty_sees_only_own_batches_lead_sees_all(self):
        self.assertEqual([b["code"] for b in self.c1.get("/api/batches/").json()], ["B1"])
        self.assertEqual(len(self.cl.get("/api/batches/").json()), 2)
        self.assertEqual(self.c2.get(f"/api/batches/{self.b1.id}/").status_code, 404)

    def test_only_lead_creates_batches(self):
        body = {"code": "NEW", "faculty": self.f1.id, "slot_no": 3, "start_date": "2026-12-07"}
        self.assertEqual(self.c1.post("/api/batches/", body, format="json").status_code, 403)
        self.assertEqual(self.cl.post("/api/batches/", body, format="json").status_code, 201)

    def test_create_batch_blocks_slot_clash_and_copies_syllabus(self):
        course = Course.objects.create(name="C", duration_months=3)
        SyllabusTemplateItem.objects.create(course=course, order=1, session_no=1, title="S1")
        r = self.cl.post("/api/batches/", {"code": "N1", "course": course.id, "faculty": self.f1.id,
                                           "slot_no": 1, "start_date": "2026-12-07"}, format="json")
        self.assertEqual(r.status_code, 400)  # f1 already has slot 1
        r = self.cl.post("/api/batches/", {"code": "N1", "course": course.id, "faculty": self.f1.id,
                                           "slot_no": 4, "start_date": "2026-12-07"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["end_date"], "2027-03-07")
        self.assertEqual(Batch.objects.get(code="N1").syllabus.count(), 1)

    def test_faculty_adds_students_to_own_batch_only(self):
        body = {"name": "New Kid", "email": "kid@x.com"}
        self.assertEqual(self.c1.post(f"/api/batches/{self.b1.id}/students/", body, format="json").status_code, 201)
        self.assertEqual(self.c2.post(f"/api/batches/{self.b1.id}/students/", body, format="json").status_code, 404)
        # lead may add anywhere; duplicates are refused
        self.assertEqual(self.cl.post(f"/api/batches/{self.b1.id}/students/", body, format="json").status_code, 400)

    def test_attendance_roundtrip_holiday_future_and_foreign(self):
        url = f"/api/batches/{self.b1.id}/attendance/"
        r = self.c1.post(url, {"date": "2026-12-01", "records": [
            {"enrollment": self.e1.id, "status": "P"}, {"enrollment": self.e2.id, "status": "A"}]}, format="json")
        self.assertEqual(r.status_code, 200)
        got = self.c1.get(url + "?date=2026-12-01").json()["rows"]
        self.assertEqual({x["name"]: x["status"] for x in got}, {"One": "P", "Two": "A"})
        Holiday.objects.create(date=date(2026, 12, 2), name="Festival")
        self.assertEqual(self.c1.post(url, {"date": "2026-12-02", "records": []}, format="json").status_code, 400)
        self.assertEqual(self.c1.post(url, {"date": "2999-01-01", "records": []}, format="json").status_code, 400)
        self.assertEqual(self.c2.post(url, {"date": "2026-12-01", "records": []}, format="json").status_code, 404)
        other = make(self.b2, "Zed", [])
        self.assertEqual(self.c1.post(url, {"date": "2026-12-01", "records": [
            {"enrollment": other.id, "status": "P"}]}, format="json").status_code, 400)
        self.assertEqual(self.c1.post(url, {"date": "2026-12-01", "records": [
            {"enrollment": self.e1.id, "status": "X"}]}, format="json").status_code, 400)

    def test_weekly_exam_with_faculty_chosen_max_average_rank(self):
        ex1 = self.c1.post(f"/api/batches/{self.b1.id}/exams/", {"name": "E1", "max_marks": 25}, format="json").json()
        ex2 = self.c1.post(f"/api/batches/{self.b1.id}/exams/", {"name": "E2", "max_marks": 50}, format="json").json()
        for ex, a, b in ((ex1, 25, 10), (ex2, 25, None)):
            self.c1.post(f"/api/exams/{ex['id']}/marks/", {"records": [
                {"enrollment": self.e1.id, "marks": a},
                {"enrollment": self.e2.id, "marks": b, "absent": b is None}]}, format="json")
        by = {r["name"]: r for r in self.c1.get(f"/api/batches/{self.b1.id}/exam-summary/").json()["rows"]}
        self.assertEqual(Decimal(by["One"]["average_percent"]), Decimal("75.00"))
        self.assertEqual(by["One"]["rank"], 1)
        self.assertEqual(Decimal(by["Two"]["average_percent"]), Decimal("40.00"))
        self.assertEqual(self.c2.post(f"/api/exams/{ex1['id']}/marks/", {"records": []}, format="json").status_code, 404)

    def test_marks_out_of_range(self):
        ex = self.c1.post(f"/api/batches/{self.b1.id}/exams/", {"name": "E", "max_marks": 25}, format="json").json()
        r = self.c1.post(f"/api/exams/{ex['id']}/marks/", {"records": [{"enrollment": self.e1.id, "marks": 30}]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_mock_with_criteria_and_totals(self):
        crit = [{"group": "Technical", "name": "OOPs", "max_marks": 4},
                {"group": "Technical", "name": "Practical", "max_marks": 6},
                {"group": "Communication", "name": "Clarity", "max_marks": 10}]
        ex = self.c1.post(f"/api/batches/{self.b1.id}/exams/", {"name": "Mock 1", "kind": "mock", "criteria": crit},
                          format="json").json()
        self.assertEqual(Decimal(ex["max_marks"]), Decimal(20))
        ids = {c["name"]: str(c["id"]) for c in ex["criteria"]}
        r = self.c1.post(f"/api/exams/{ex['id']}/marks/", {"records": [
            {"enrollment": self.e1.id, "criteria": {ids["OOPs"]: 3, ids["Practical"]: 5, ids["Clarity"]: 8}},
            {"enrollment": self.e2.id, "absent": True}]}, format="json")
        self.assertEqual(r.status_code, 200)
        row = {x["name"]: x for x in self.c1.get(f"/api/batches/{self.b1.id}/exam-summary/").json()["rows"]}["One"]
        self.assertEqual(Decimal(str(row["cells"][0]["marks"])), Decimal(16))
        self.assertEqual(Decimal(row["average_percent"]), Decimal("80.00"))
        bad = self.c1.post(f"/api/exams/{ex['id']}/marks/", {"records": [
            {"enrollment": self.e1.id, "criteria": {ids["OOPs"]: 9}}]}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_users_and_holidays_are_manager_only(self):
        self.assertEqual(self.c1.post("/api/faculty/", {"username": "z", "password": "longenough1"}, format="json").status_code, 403)
        r = self.cl.post("/api/faculty/", {"username": "z", "password": "longenough1", "name": "Zed"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.c1.post("/api/holidays/", {"date": "2026-12-25", "name": "Xmas"}, format="json").status_code, 403)
        self.assertEqual(self.cl.post("/api/holidays/", {"date": "2026-12-25", "name": "Xmas"}, format="json").status_code, 201)

    def test_split_and_transfer_endpoints_manager_only(self):
        course = Course.objects.create(name="C2", duration_months=3)
        body = {"code": "S1", "course": course.id, "faculty": self.f2.id, "slot_no": 3, "enrollments": [self.e1.id]}
        self.assertEqual(self.c1.post(f"/api/batches/{self.b1.id}/split/", body, format="json").status_code, 403)
        r = self.cl.post(f"/api/batches/{self.b1.id}/split/", body, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        r = self.cl.post(f"/api/batches/{self.b1.id}/transfer/", {"enrollment": self.e2.id, "to_batch": self.b2.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        again = self.cl.post(f"/api/batches/{self.b1.id}/transfer/", {"enrollment": self.e2.id, "to_batch": self.b2.id}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_override_set_and_clear(self):
        url = f"/api/batches/{self.b1.id}/override/"
        self.c1.post(url, {"enrollment": self.e1.id, "year": 2026, "month": 11, "status": "Drop"}, format="json")
        self.e1.refresh_from_db()
        self.assertFalse(self.e1.is_active)
        self.c1.post(url, {"enrollment": self.e1.id, "year": 2026, "month": 11, "status": ""}, format="json")
        self.assertEqual(MonthlyOverride.objects.count(), 0)


class ImportTests(TestCase):
    def test_real_files_if_present(self):
        import os
        from django.core.management import call_command
        d = "/mnt/user-data/uploads"
        if not os.path.isdir(d):
            self.skipTest("sample exports not available")
        call_command("import_sheets", d, verbosity=0)
        rows = {r["name"].strip(): r for r in batch_report(Batch.objects.get(code="CAM26-42"))["rows"]}
        aug = rows["Shanu Thomas"]["months"][0]
        self.assertEqual((aug["present"], aug["total"]), (6, 10))
        self.assertEqual(aug["status"], "Att. Short")  # exactly 60% -> Att. Short
        b = Batch.objects.get(code="CAM26-42")
        self.assertEqual((b.slot_no, b.course.name), (2, "Python Full Stack + DSML"))
        self.assertTrue(b.course.template.exists())


class PasswordTests(TestCase):
    def setUp(self):
        self.lead = user("lead", "lead")
        self.f1 = user("f1")
        self.f1.set_password("OldPass#2468"); self.f1.save()
        self.api = APIClient()

    def login(self, name, pw):
        return self.api.post("/api/auth/login/", {"username": name, "password": pw}, format="json")

    def test_forgot_is_same_reply_for_unknown_user_and_creates_one_request(self):
        from core.models import PasswordResetRequest
        a = self.api.post("/api/auth/forgot/", {"username": "f1"}, format="json")
        b = self.api.post("/api/auth/forgot/", {"username": "nobody"}, format="json")
        self.assertEqual(a.status_code, 200)
        self.assertEqual(a.json(), b.json())
        self.api.post("/api/auth/forgot/", {"username": "f1"}, format="json")  # repeat
        self.assertEqual(PasswordResetRequest.objects.filter(user=self.f1, resolved=False).count(), 1)

    def test_change_password_rules_and_old_token_revoked(self):
        old = self.login("f1", "OldPass#2468").json()["token"]
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Token {old}")
        self.assertEqual(c.post("/api/auth/change-password/", {"current": "wrong", "new": "NewPass#9753"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/auth/change-password/", {"current": "OldPass#2468", "new": "short"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/auth/change-password/", {"current": "OldPass#2468", "new": "OldPass#2468"}, format="json").status_code, 400)
        r = c.post("/api/auth/change-password/", {"current": "OldPass#2468", "new": "NewPass#9753"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(r.json()["token"], old)
        self.assertEqual(c.get("/api/me/").status_code, 401)  # old token no longer works
        self.assertEqual(self.login("f1", "OldPass#2468").status_code, 400)
        self.assertEqual(self.login("f1", "NewPass#9753").status_code, 200)

    def test_reset_by_lead_forces_change_and_locks_everything_else(self):
        from core.models import PasswordResetRequest
        self.api.post("/api/auth/forgot/", {"username": "f1"}, format="json")
        cl = client_for(self.lead)
        r = cl.post(f"/api/faculty/{self.f1.id}/reset-password/")
        self.assertEqual(r.status_code, 200)
        temp = r.json()["temporary_password"]
        self.assertFalse(PasswordResetRequest.objects.filter(user=self.f1, resolved=False).exists())
        tok = self.login("f1", temp)
        self.assertEqual(tok.status_code, 200)
        self.assertTrue(tok.json()["must_change_password"])
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Token {tok.json()['token']}")
        self.assertEqual(c.get("/api/me/").status_code, 200)
        self.assertEqual(c.get("/api/batches/").status_code, 403)   # locked until the password is changed
        self.assertEqual(c.get("/api/courses/").status_code, 403)
        r = c.post("/api/auth/change-password/", {"current": temp, "new": "FreshPass#7531"}, format="json")
        self.assertEqual(r.status_code, 200)
        c.credentials(HTTP_AUTHORIZATION=f"Token {r.json()['token']}")
        self.assertEqual(c.get("/api/batches/").status_code, 200)

    def test_only_managers_reset_and_only_tech_head_resets_managers(self):
        self.assertEqual(client_for(self.f1).post(f"/api/faculty/{self.lead.id}/reset-password/").status_code, 403)
        other = user("lead2", "lead")
        self.assertEqual(client_for(self.lead).post(f"/api/faculty/{other.id}/reset-password/").status_code, 403)
        head = user("head", "tech_head")
        self.assertEqual(client_for(head).post(f"/api/faculty/{other.id}/reset-password/").status_code, 200)

    def test_faculty_list_flags_pending_requests(self):
        self.api.post("/api/auth/forgot/", {"username": "f1"}, format="json")
        rows = {r["username"]: r for r in client_for(self.lead).get("/api/faculty/").json()}
        self.assertTrue(rows["f1"]["reset_requested"])
        self.assertFalse(rows["lead"]["reset_requested"])
