"""One-shot, idempotent setup for a hosted demo (Render's free plan has no shell, so this runs on start).

Creates the default courses, the logins and - only if the database is empty - FAKE demo data.
Env:  DEMO_PASSWORD  password for every demo login (required, min 8 chars)
      DEMO_DATA=0    skip the fake batches/students (just create logins + courses)
"""
import os
import random
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import (
    AttendanceRecord, Batch, Course, Enrollment, Exam, ExamMark, Profile, Student, SyllabusItem,
    SyllabusTemplateItem,
)

LOGINS = [  # username, name, role
    ("admin", "Technical Head", "tech_head"),
    ("lead", "Operational Lead", "lead"),
    ("anu", "Anu Faculty", "faculty"),
    ("ravi", "Ravi Faculty", "faculty"),
    ("meera", "Meera Faculty", "faculty"),
]
FIRST = ["Aarav", "Diya", "Neha", "Rohan", "Fathima", "Joel", "Anjana", "Kiran", "Sneha", "Arjun", "Nimisha", "Adil",
         "Lakshmi", "Vishnu", "Hana", "Gokul", "Ammu", "Sidharth"]
LAST = ["Nair", "Menon", "Thomas", "Kumar", "Ali", "Varghese", "Das", "Pillai"]
TOPICS = ["Python basics", "Data types", "Control flow", "Functions", "OOP", "File handling", "Exceptions", "SQL basics",
          "Joins", "Git basics", "NumPy", "Pandas", "Matplotlib", "EDA", "Regression", "Classification"]


class Command(BaseCommand):
    help = "Create demo logins, default courses and (if empty) fake demo data. Safe to run on every start."

    def handle(self, **opts):
        call_command("seed_defaults", verbosity=0)
        pw = os.environ.get("DEMO_PASSWORD", "")
        if len(pw) < 8:
            self.stdout.write(self.style.WARNING("DEMO_PASSWORD not set (min 8 chars) - skipping logins"))
            return
        users = {}
        for username, name, role in LOGINS:
            u, created = User.objects.get_or_create(username=username, defaults={"first_name": name})
            if created:
                u.set_password(pw)
                u.is_staff = u.is_superuser = (role == "tech_head")
                u.save()
            Profile.objects.get_or_create(user=u, defaults={"role": role})
            users[username] = u
        if os.environ.get("DEMO_DATA", "1") == "0" or Batch.objects.exists():
            self.stdout.write("Logins ready; demo data skipped")
            return

        rnd = random.Random(7)  # deterministic fake data
        course = Course.objects.get(name="Python Full Stack + DSML")
        for i, t in enumerate(TOPICS, 1):
            SyllabusTemplateItem.objects.get_or_create(
                course=course, order=i, defaults={"module": "Foundations" if i <= 10 else "Data Science",
                                                  "session_no": i, "title": t})
        today = date.today()
        start = today - timedelta(days=40)
        setups = [("DEMO-01", "anu", 1, 14), ("DEMO-02", "ravi", 2, 12), ("DEMO-03", "meera", 4, 10)]
        n = 0
        for code, fac, slot, size in setups:
            b = Batch.objects.create(code=code, course=course, faculty=users[fac], slot_no=slot,
                                     start_date=start, end_date=start + timedelta(days=180))
            for t in SyllabusTemplateItem.objects.filter(course=course):
                SyllabusItem.objects.create(batch=b, order=t.order, module=t.module, session_no=t.session_no,
                                            title=t.title)
            done = rnd.randint(5, 11)
            for it in b.syllabus.filter(order__lte=done):
                it.status, it.completed_on = "completed", start + timedelta(days=it.order * 3)
                it.save()
            exam = Exam.objects.create(batch=b, name="Weekly Test 1", date=start + timedelta(days=14), max_marks=25)
            for _ in range(size):
                n += 1
                s = Student.objects.create(
                    name=f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", email=f"demo.student{n}@example.com",
                    phone=f"90000{n:05d}")
                e = Enrollment.objects.create(student=s, batch=b, track=rnd.choice(["DSML", "Full Stack"]),
                                              mode=rnd.choice(["Offline", "Online"]), joined_on=start)
                keen = rnd.choice([0.95, 0.85, 0.7, 0.5])  # varied attendance so the 60% rule shows both outcomes
                d = start
                while d < today:
                    AttendanceRecord.objects.create(
                        enrollment=e, date=d, status="P" if rnd.random() < keen else ("L" if rnd.random() < .3 else "A"))
                    d += timedelta(days=1)
                ExamMark.objects.create(exam=exam, enrollment=e, marks=rnd.randint(8, 25))
        self.stdout.write(self.style.SUCCESS("Demo logins and FAKE demo data created"))