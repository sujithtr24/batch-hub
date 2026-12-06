import csv
import io
import secrets
from datetime import date as date_cls
from decimal import Decimal, InvalidOperation

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.throttling import AnonRateThrottle
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import (
    SLOT_TIMES, AttendanceRecord, Batch, Course, CriterionMark, Enrollment, Exam, ExamCriterion, ExamMark,
    Holiday, MockTemplate, MonthlyOverride, PasswordResetRequest, Profile, Student, SyllabusItem,
    SyllabusTemplateItem, TemplateCriterion,
)
from .permissions import MANAGER_ROLES, ManagerWritesOnly, can_work_in, is_manager, role_of
from .services import (
    RuleError, add_months, batch_report, check_slot_free, copy_template_to_batch, free_slots, pct,
    split_batch, transfer_student,
)

MONTH_ABBR = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def need_manager(request):
    if not is_manager(request.user):
        raise PermissionDenied("Only the Faculty Operational Lead or Technical Head can do this")


def need_batch_access(request, batch):
    if not can_work_in(request.user, batch):
        raise PermissionDenied("This batch is assigned to another faculty")


def rule(fn):
    """Turn RuleError into a clean 400."""
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except RuleError as e:
            raise ValidationError({"detail": str(e)})
    wrapper.__name__ = fn.__name__
    return wrapper


def dec(v, field="value"):
    try:
        return Decimal(str(v))
    except InvalidOperation:
        raise ValidationError({"detail": f"{field} must be a number"})


# --------------------------------------------------------------------------- auth / me
class LoginThrottle(AnonRateThrottle):
    scope = "login"


class ForgotThrottle(AnonRateThrottle):
    scope = "forgot"


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def login(request):
    user = authenticate(username=request.data.get("username"), password=request.data.get("password"))
    if not user:
        return Response({"detail": "Invalid username or password"}, status=400)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, **me_payload(user)})


def me_payload(user):
    profile = getattr(user, "profile", None)
    return {"id": user.id, "username": user.get_username(), "name": user.get_full_name() or user.get_username(),
            "role": role_of(user), "is_manager": is_manager(user),
            "must_change_password": bool(profile and profile.must_change_password)}


# --------------------------------------------------------------------------- passwords
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ForgotThrottle])
def forgot_password(request):
    """Records a request for the Lead to act on. The reply is identical whether or not the username exists."""
    username = (request.data.get("username") or "").strip()
    user = User.objects.filter(username=username, is_active=True).first() if username else None
    if user and not PasswordResetRequest.objects.filter(user=user, resolved=False).exists():
        PasswordResetRequest.objects.create(user=user)
    return Response({"detail": "If that username exists, the Operational Lead has been notified "
                               "and will give you a temporary password."})


@api_view(["POST"])
def change_password(request):
    """Signed-in user changes their own password. Old tokens stop working; a fresh one is returned."""
    current, new = request.data.get("current", ""), request.data.get("new", "")
    user = request.user
    if not user.check_password(current):
        raise ValidationError({"detail": "Current password is incorrect"})
    if new == current:
        raise ValidationError({"detail": "New password must be different from the current one"})
    try:
        validate_password(new, user)
    except DjangoValidationError as e:
        raise ValidationError({"detail": " ".join(e.messages)})
    with transaction.atomic():
        user.set_password(new)
        user.save()
        Profile.objects.filter(user=user).update(must_change_password=False)
        PasswordResetRequest.objects.filter(user=user, resolved=False).update(resolved=True)
        Token.objects.filter(user=user).delete()
        token = Token.objects.create(user=user)
    return Response({"token": token.key})


@api_view(["POST"])
def reset_password(request, pk):
    """Manager issues a one-time temporary password (shown once). The user must change it at next sign-in."""
    need_manager(request)
    target = User.objects.filter(pk=pk, is_active=True).first()
    if target is None:
        raise ValidationError({"detail": "unknown user"})
    if role_of(target) in MANAGER_ROLES and role_of(request.user) != "tech_head":
        raise PermissionDenied("Only the Technical Head can reset a manager's password")
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    temp = "".join(secrets.choice(alphabet) for _ in range(10))
    with transaction.atomic():
        target.set_password(temp)
        target.save()
        profile, _ = Profile.objects.get_or_create(user=target)
        profile.must_change_password = True
        profile.save()
        PasswordResetRequest.objects.filter(user=target, resolved=False).update(resolved=True)
        Token.objects.filter(user=target).delete()
    return Response({"username": target.get_username(), "temporary_password": temp})


@api_view(["GET"])
def me(request):
    return Response({**me_payload(request.user), "slots": {k: {"start": a, "end": b} for k, (a, b) in SLOT_TIMES.items()}})


# --------------------------------------------------------------------------- serializers
class CourseSerializer(serializers.ModelSerializer):
    session_count = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = ["id", "name", "duration_months", "is_active", "session_count"]

    def get_session_count(self, c):
        return c.template.count()


class BatchSerializer(serializers.ModelSerializer):
    course_name = serializers.CharField(source="course.name", read_only=True, default="")
    faculty_name = serializers.SerializerMethodField()
    slot_label = serializers.SerializerMethodField()
    student_count = serializers.SerializerMethodField()
    syllabus_done = serializers.SerializerMethodField()
    syllabus_total = serializers.SerializerMethodField()
    parent_code = serializers.CharField(source="parent.code", read_only=True, default="")

    class Meta:
        model = Batch
        fields = ["id", "code", "course", "course_name", "faculty", "faculty_name", "slot_no", "slot_label",
                  "start_date", "end_date", "status", "parent", "parent_code", "student_count",
                  "syllabus_done", "syllabus_total"]
        read_only_fields = ["parent"]

    def get_faculty_name(self, b):
        return (b.faculty.get_full_name() or b.faculty.get_username()) if b.faculty else ""

    def get_slot_label(self, b):
        if not b.slot_no:
            return ""
        s, e = SLOT_TIMES[b.slot_no]
        return f"Slot {b.slot_no} · {s}-{e}"

    def get_student_count(self, b):
        return b.enrollments.filter(is_active=True).count()

    def get_syllabus_total(self, b):
        return b.syllabus.count()

    def get_syllabus_done(self, b):
        return b.syllabus.filter(status="completed").count()


class EnrollmentSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="student.name", read_only=True)
    email = serializers.CharField(source="student.email", read_only=True)
    phone = serializers.CharField(source="student.phone", read_only=True)

    class Meta:
        model = Enrollment
        fields = ["id", "student", "batch", "name", "email", "phone", "track", "mode", "note",
                  "is_active", "end_reason", "joined_on", "left_on", "carry_over"]
        read_only_fields = ["student", "batch", "is_active", "end_reason", "joined_on", "left_on", "carry_over"]


class SyllabusSerializer(serializers.ModelSerializer):
    class Meta:
        model = SyllabusItem
        fields = "__all__"
        read_only_fields = ["batch", "order", "module", "session_no", "title"]


class CriterionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExamCriterion
        fields = ["id", "group", "name", "max_marks", "order"]


class ExamSerializer(serializers.ModelSerializer):
    criteria = CriterionSerializer(many=True, read_only=True)

    class Meta:
        model = Exam
        fields = ["id", "batch", "name", "kind", "date", "max_marks", "criteria"]
        read_only_fields = ["batch"]


# --------------------------------------------------------------------------- courses / holidays / users
class CourseViewSet(viewsets.ModelViewSet):
    queryset = Course.objects.all()
    serializer_class = CourseSerializer
    permission_classes = [ManagerWritesOnly]


@api_view(["GET", "POST"])
def holidays(request):
    if request.method == "POST":
        need_manager(request)
        h, _ = Holiday.objects.update_or_create(
            date=request.data["date"], defaults={"name": request.data.get("name", "Holiday")})
        return Response({"id": h.id, "date": h.date, "name": h.name}, status=201)
    return Response([{"id": h.id, "date": h.date, "name": h.name} for h in Holiday.objects.all()])


@api_view(["DELETE"])
def holiday_delete(request, pk):
    need_manager(request)
    Holiday.objects.filter(pk=pk).delete()
    return Response(status=204)


@api_view(["GET", "POST"])
def faculty(request):
    """List people (with their free slots) or create a new faculty login (managers only)."""
    if request.method == "POST":
        need_manager(request)
        d = request.data
        if not d.get("username") or not d.get("password"):
            raise ValidationError({"detail": "username and password are required"})
        if len(d["password"]) < 8:
            raise ValidationError({"detail": "password must be at least 8 characters"})
        if User.objects.filter(username=d["username"]).exists():
            raise ValidationError({"detail": "username already exists"})
        role = d.get("role", "faculty")
        if role not in ("faculty", "lead", "tech_head"):
            raise ValidationError({"detail": "invalid role"})
        user = User.objects.create_user(d["username"], password=d["password"], first_name=d.get("name", ""))
        Profile.objects.create(user=user, role=role, phone=d.get("phone", ""))
    out = []
    for u in User.objects.filter(is_active=True).select_related("profile").order_by("first_name", "username"):
        out.append({**me_payload(u), "phone": getattr(getattr(u, "profile", None), "phone", ""),
                    "free_slots": free_slots(u),
                    "reset_requested": PasswordResetRequest.objects.filter(user=u, resolved=False).exists(),
                    "active_batches": u.batches.filter(status="active").count()})
    return Response(out, status=201 if request.method == "POST" else 200)


@api_view(["GET"])
def slot_grid(request):
    """Faculty x slot grid showing which active batch occupies each slot."""
    grid = []
    for u in User.objects.filter(is_active=True).order_by("first_name", "username"):
        cells = {n: None for n in SLOT_TIMES}
        for b in u.batches.filter(status="active", slot_no__isnull=False):
            cells[b.slot_no] = {"id": b.id, "code": b.code, "course": b.course.name if b.course else "",
                                "students": b.enrollments.filter(is_active=True).count()}
        grid.append({"faculty": u.id, "name": u.get_full_name() or u.get_username(), "slots": cells})
    return Response({"slots": {n: {"start": a, "end": b} for n, (a, b) in SLOT_TIMES.items()}, "rows": grid})


# --------------------------------------------------------------------------- batches
class BatchViewSet(viewsets.ModelViewSet):
    serializer_class = BatchSerializer

    def get_queryset(self):
        qs = Batch.objects.select_related("course", "faculty", "parent")
        return qs if is_manager(self.request.user) else qs.filter(faculty=self.request.user)

    # ---- create / edit: managers only
    @rule
    def create(self, request, *a, **kw):
        need_manager(request)
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        v = ser.validated_data
        check_slot_free(v.get("faculty"), v.get("slot_no"))
        with transaction.atomic():
            batch = ser.save()
            if batch.course and batch.start_date and not batch.end_date:
                batch.end_date = add_months(batch.start_date, batch.course.duration_months)
                batch.save()
            copy_template_to_batch(batch)
        return Response(self.get_serializer(batch).data, status=201)

    @rule
    def update(self, request, *a, **kw):
        need_manager(request)
        batch = self.get_object()
        ser = self.get_serializer(batch, data=request.data, partial=kw.get("partial", False))
        ser.is_valid(raise_exception=True)
        v = ser.validated_data
        if v.get("status", batch.status) == "active":
            check_slot_free(v.get("faculty", batch.faculty), v.get("slot_no", batch.slot_no), batch.id)
        ser.save()
        return Response(ser.data)

    def destroy(self, request, *a, **kw):
        need_manager(request)
        batch = self.get_object()
        if batch.enrollments.exists():
            raise ValidationError({"detail": "This batch has students. Mark it Completed instead of deleting."})
        return super().destroy(request, *a, **kw)

    # ---- roster
    @action(detail=True, methods=["get", "post"])
    def students(self, request, pk=None):
        batch = self.get_object()
        if request.method == "POST":
            need_batch_access(request, batch)
            data = request.data
            if not (data.get("name") or "").strip():
                raise ValidationError({"detail": "name is required"})
            email = (data.get("email") or "").strip().lower() or None
            student = Student.objects.filter(email=email).first() if email else None
            if student is None:
                student = Student.objects.create(
                    name=data["name"].strip(), email=email, phone=data.get("phone", ""),
                    parent_phone=data.get("parent_phone", ""))
            enr, created = Enrollment.objects.get_or_create(
                student=student, batch=batch,
                defaults={"track": data.get("track", ""), "mode": data.get("mode", ""),
                          "joined_on": date_cls.today()})
            if not created and enr.is_active:
                raise ValidationError({"detail": f"{student.name} is already in this batch"})
            if not created:  # re-joining a batch they left
                enr.is_active, enr.end_reason, enr.left_on = True, "", None
                enr.save()
            return Response(EnrollmentSerializer(enr).data, status=201)
        qs = batch.enrollments.select_related("student")
        if request.query_params.get("all") != "1":
            qs = qs.filter(is_active=True)
        return Response(EnrollmentSerializer(qs, many=True).data)

    # ---- split / transfer (managers)
    @action(detail=True, methods=["post"])
    @rule
    def split(self, request, pk=None):
        need_manager(request)
        parent = self.get_object()
        d = request.data
        try:
            course = Course.objects.get(pk=d["course"]) if d.get("course") else None
            fac = User.objects.get(pk=d["faculty"]) if d.get("faculty") else None
        except (Course.DoesNotExist, User.DoesNotExist):
            raise ValidationError({"detail": "unknown course or faculty"})
        if not d.get("code"):
            raise ValidationError({"detail": "new batch code is required"})
        child = split_batch(
            parent, d["code"].strip(), course, fac, d.get("slot_no") or None, d.get("enrollments", []),
            date_cls.fromisoformat(d["start_date"]) if d.get("start_date") else None)
        return Response(BatchSerializer(child).data, status=201)

    @action(detail=True, methods=["post"])
    @rule
    def transfer(self, request, pk=None):
        need_manager(request)
        batch = self.get_object()
        enr = batch.enrollments.filter(pk=request.data.get("enrollment")).first()
        to = Batch.objects.filter(pk=request.data.get("to_batch")).first()
        if not enr or not to:
            raise ValidationError({"detail": "enrollment and to_batch are required"})
        new = transfer_student(enr, to, date_cls.fromisoformat(request.data["date"]) if request.data.get("date") else None)
        return Response(EnrollmentSerializer(new).data, status=201)

    # ---- daily attendance
    @action(detail=True, methods=["get", "post"])
    def attendance(self, request, pk=None):
        batch = self.get_object()
        if request.method == "GET":
            d = date_cls.fromisoformat(request.query_params["date"])
            existing = dict(AttendanceRecord.objects.filter(
                enrollment__batch=batch, date=d).values_list("enrollment_id", "status"))
            roster = batch.enrollments.filter(is_active=True).select_related("student")
            hol = Holiday.objects.filter(date=d).first()
            return Response({
                "date": d, "holiday": hol.name if hol else None,
                "rows": [{"enrollment": e.id, "name": e.student.name, "mode": e.mode,
                          "status": existing.get(e.id, "")} for e in roster]})
        need_batch_access(request, batch)
        d = date_cls.fromisoformat(request.data["date"])
        if d > date_cls.today():
            raise ValidationError({"detail": "Cannot mark attendance for a future date"})
        hol = Holiday.objects.filter(date=d).first()
        if hol:
            raise ValidationError({"detail": f"{d} is a holiday ({hol.name})"})
        valid = set(batch.enrollments.filter(is_active=True).values_list("id", flat=True))
        records = request.data["records"]
        for rec in records:
            if rec["enrollment"] not in valid:
                raise ValidationError({"detail": "enrollment is not an active student of this batch"})
            if rec["status"] not in ("P", "L", "A", ""):
                raise ValidationError({"detail": "status must be P, L, A or empty"})
        with transaction.atomic():
            for rec in records:
                if rec["status"]:
                    AttendanceRecord.objects.update_or_create(
                        enrollment_id=rec["enrollment"], date=d, defaults={"status": rec["status"]})
                else:
                    AttendanceRecord.objects.filter(enrollment_id=rec["enrollment"], date=d).delete()
        return Response({"saved": len(records)})

    @action(detail=True, methods=["get"])
    def syllabus(self, request, pk=None):
        return Response(SyllabusSerializer(self.get_object().syllabus.all(), many=True).data)

    # ---- exams
    @action(detail=True, methods=["get", "post"])
    @rule
    def exams(self, request, pk=None):
        batch = self.get_object()
        if request.method == "GET":
            return Response(ExamSerializer(batch.exams.prefetch_related("criteria"), many=True).data)
        need_batch_access(request, batch)
        d = request.data
        kind = d.get("kind", "weekly")
        if not (d.get("name") or "").strip():
            raise ValidationError({"detail": "exam name is required"})
        with transaction.atomic():
            if kind == "mock":
                criteria = d.get("criteria")
                if not criteria and d.get("template"):
                    t = MockTemplate.objects.filter(pk=d["template"]).first()
                    if not t:
                        raise ValidationError({"detail": "unknown template"})
                    criteria = [{"group": c.group, "name": c.name, "max_marks": c.max_marks}
                                for c in t.criteria.all()]
                if not criteria:
                    raise ValidationError({"detail": "a mock needs criteria (or a template)"})
                total = sum(dec(c["max_marks"], "max_marks") for c in criteria)
                if total <= 0 or any(dec(c["max_marks"]) <= 0 for c in criteria):
                    raise ValidationError({"detail": "criteria max marks must be positive"})
                exam = Exam.objects.create(batch=batch, name=d["name"].strip(), kind="mock",
                                           date=d.get("date") or None, max_marks=total, created_by=request.user)
                for i, c in enumerate(criteria):
                    ExamCriterion.objects.create(exam=exam, group=c["group"], name=c["name"],
                                                 max_marks=dec(c["max_marks"]), order=i)
            else:
                mx = dec(d.get("max_marks", 25), "max_marks")
                if mx <= 0:
                    raise ValidationError({"detail": "max_marks must be positive"})
                exam = Exam.objects.create(batch=batch, name=d["name"].strip(), kind="weekly",
                                           date=d.get("date") or None, max_marks=mx, created_by=request.user)
        return Response(ExamSerializer(exam).data, status=201)

    @action(detail=True, methods=["get"], url_path="exam-summary")
    def exam_summary(self, request, pk=None):
        """Per student: each exam as % of its max, average %, rank (equal averages share a rank)."""
        batch = self.get_object()
        exams = list(batch.exams.prefetch_related("criteria"))
        weekly = {(m.enrollment_id, m.exam_id): m for m in ExamMark.objects.filter(exam__batch=batch)}
        crit_totals = {}
        for cm in CriterionMark.objects.filter(criterion__exam__batch=batch).select_related("criterion"):
            key = (cm.enrollment_id, cm.criterion.exam_id)
            g = crit_totals.setdefault(key, {})
            g[cm.criterion.group] = g.get(cm.criterion.group, Decimal(0)) + cm.marks
        rows = []
        for e in batch.enrollments.select_related("student"):
            cells, percents = [], []
            for ex in exams:
                if ex.kind == "mock":
                    groups = crit_totals.get((e.id, ex.id))
                    absent = bool(weekly.get((e.id, ex.id)) and weekly[(e.id, ex.id)].absent)
                    total = sum(groups.values()) if groups else None
                    cells.append({"exam": ex.id, "marks": total, "absent": absent, "groups": groups or {}})
                    if total is not None:
                        percents.append(total * 100 / ex.max_marks)
                else:
                    m = weekly.get((e.id, ex.id))
                    if m and m.marks is not None:
                        cells.append({"exam": ex.id, "marks": m.marks, "absent": False})
                        percents.append(m.marks * 100 / ex.max_marks)
                    else:
                        cells.append({"exam": ex.id, "marks": None, "absent": bool(m and m.absent)})
            avg = (sum(percents) / len(percents)).quantize(Decimal("0.01")) if percents else None
            rows.append({"enrollment": e.id, "name": e.student.name, "active": e.is_active,
                         "cells": cells, "average_percent": avg, "rank": None})
        ranked = sorted([r for r in rows if r["average_percent"] is not None], key=lambda r: -r["average_percent"])
        last, rank = None, 0
        for i, r in enumerate(ranked, 1):
            if r["average_percent"] != last:
                rank, last = i, r["average_percent"]
            r["rank"] = rank
        return Response({"exams": ExamSerializer(exams, many=True).data, "rows": rows})

    # ---- master report
    @action(detail=True, methods=["get"])
    def report(self, request, pk=None):
        batch = self.get_object()
        data = batch_report(batch)
        if request.query_params.get("format") == "csv":
            return self._csv(batch, data)
        return Response({
            "batch": BatchSerializer(batch).data,
            "months": [{"year": y, "month": m, "label": f"{MONTH_ABBR[m]} {y}"} for y, m in data["months"]],
            "rows": data["rows"],
        })

    def _csv(self, batch, data):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Student Name", "Track", "Mode", "Attendance %", "Note"] +
                   [f"{MONTH_ABBR[m]} {y}" for y, m in data["months"]])
        for r in data["rows"]:
            w.writerow([r["name"], r["track"], r["mode"],
                        "" if r["overall_percentage"] is None else r["overall_percentage"], r["note"]] +
                       [c["status"] for c in r["months"]])
        resp = HttpResponse(buf.getvalue(), content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="{batch.code}-master-report.csv"'
        return resp

    @action(detail=True, methods=["post"])
    def override(self, request, pk=None):
        """Set or clear a manual monthly status. status='' removes it (back to automatic)."""
        batch = self.get_object()
        need_batch_access(request, batch)
        enr = batch.enrollments.filter(pk=request.data.get("enrollment")).first()
        if not enr:
            raise ValidationError({"detail": "enrollment not in this batch"})
        y, m, s = int(request.data["year"]), int(request.data["month"]), request.data.get("status", "")
        if s == "":
            MonthlyOverride.objects.filter(enrollment=enr, year=y, month=m).delete()
        else:
            if s not in MonthlyOverride.Status.values:
                raise ValidationError({"detail": "unknown status"})
            MonthlyOverride.objects.update_or_create(enrollment=enr, year=y, month=m, defaults={"status": s})
            if s in ("Transfer", "Drop"):
                enr.is_active, enr.end_reason, enr.left_on = False, s.lower(), date_cls.today()
                enr.save()
        return Response({"ok": True})


class EnrollmentViewSet(viewsets.GenericViewSet):
    """Edit a student's track/mode/note inside a batch (faculty of that batch or a manager)."""
    serializer_class = EnrollmentSerializer

    def get_queryset(self):
        qs = Enrollment.objects.select_related("student", "batch")
        return qs if is_manager(self.request.user) else qs.filter(batch__faculty=self.request.user)

    def partial_update(self, request, pk=None):
        enr = self.get_object()
        for f in ("track", "mode", "note"):
            if f in request.data:
                setattr(enr, f, request.data[f])
        enr.save()
        s = enr.student
        for f in ("name", "phone", "parent_phone"):
            if request.data.get(f):
                setattr(s, f, request.data[f])
        s.save()
        return Response(EnrollmentSerializer(enr).data)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        """Everything on file for this student across batches (previous attendance is kept for reference)."""
        enr = self.get_object()
        out = []
        for e in Enrollment.objects.filter(student=enr.student).select_related("batch").order_by("joined_on", "id"):
            recs = list(e.attendance.values_list("status", flat=True))
            out.append({"enrollment": e.id, "batch": e.batch.code, "active": e.is_active,
                        "end_reason": e.end_reason, "carry_over": e.carry_over,
                        "present": sum(1 for r in recs if r in "PL"), "total": len(recs),
                        "percentage": pct(sum(1 for r in recs if r in "PL"), len(recs))})
        return Response(out)


class SyllabusViewSet(viewsets.GenericViewSet):
    serializer_class = SyllabusSerializer

    def get_queryset(self):
        qs = SyllabusItem.objects.select_related("batch")
        return qs if is_manager(self.request.user) else qs.filter(batch__faculty=self.request.user)

    def partial_update(self, request, pk=None):
        item = self.get_object()
        need_batch_access(request, item.batch)
        ser = SyllabusSerializer(item, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


def _exam_qs(request):
    qs = Exam.objects.select_related("batch").prefetch_related("criteria")
    return qs if is_manager(request.user) else qs.filter(batch__faculty=request.user)


class ExamViewSet(viewsets.GenericViewSet):
    serializer_class = ExamSerializer

    def get_queryset(self):
        return _exam_qs(self.request)

    def destroy(self, request, pk=None):
        exam = self.get_object()
        need_batch_access(request, exam.batch)
        exam.delete()
        return Response(status=204)

    def partial_update(self, request, pk=None):
        exam = self.get_object()
        need_batch_access(request, exam.batch)
        if "name" in request.data:
            exam.name = request.data["name"]
        if "date" in request.data:
            exam.date = request.data["date"] or None
        if "max_marks" in request.data and exam.kind == "weekly":
            mx = dec(request.data["max_marks"], "max_marks")
            if mx <= 0:
                raise ValidationError({"detail": "max_marks must be positive"})
            exam.max_marks = mx
        exam.save()
        return Response(ExamSerializer(exam).data)

    @action(detail=True, methods=["get", "post"])
    def marks(self, request, pk=None):
        exam = self.get_object()
        roster = exam.batch.enrollments.filter(is_active=True).select_related("student")
        if request.method == "GET":
            existing = {m.enrollment_id: m for m in exam.marks.all()}
            cm = {}
            for c in CriterionMark.objects.filter(criterion__exam=exam):
                cm.setdefault(c.enrollment_id, {})[c.criterion_id] = c.marks
            rows = []
            for e in roster:
                m = existing.get(e.id)
                rows.append({"enrollment": e.id, "name": e.student.name,
                             "marks": m.marks if m else None, "absent": bool(m and m.absent),
                             "criteria": cm.get(e.id, {})})
            return Response({"exam": ExamSerializer(exam).data, "rows": rows})
        need_batch_access(request, exam.batch)
        valid = set(roster.values_list("id", flat=True))
        crit = {c.id: c for c in exam.criteria.all()}
        with transaction.atomic():
            for rec in request.data["records"]:
                eid = rec["enrollment"]
                if eid not in valid:
                    raise ValidationError({"detail": "enrollment is not an active student of this batch"})
                absent = bool(rec.get("absent"))
                if exam.kind == "mock":
                    ExamMark.objects.update_or_create(exam=exam, enrollment_id=eid, defaults={"absent": absent})
                    CriterionMark.objects.filter(criterion__exam=exam, enrollment_id=eid).delete()
                    if absent:
                        continue
                    for cid, raw in (rec.get("criteria") or {}).items():
                        if raw in (None, ""):
                            continue
                        c = crit.get(int(cid))
                        if c is None:
                            raise ValidationError({"detail": "unknown criterion"})
                        v = dec(raw, c.name)
                        if not 0 <= v <= c.max_marks:
                            raise ValidationError({"detail": f"{c.name}: marks must be between 0 and {c.max_marks}"})
                        CriterionMark.objects.create(criterion=c, enrollment_id=eid, marks=v)
                else:
                    raw = rec.get("marks")
                    if raw in (None, "") and not absent:
                        ExamMark.objects.filter(exam=exam, enrollment_id=eid).delete()
                        continue
                    v = None if absent else dec(raw, "marks")
                    if v is not None and not 0 <= v <= exam.max_marks:
                        raise ValidationError({"detail": f"marks must be between 0 and {exam.max_marks}"})
                    ExamMark.objects.update_or_create(exam=exam, enrollment_id=eid,
                                                      defaults={"marks": v, "absent": absent})
        return Response({"saved": len(request.data["records"])})


# --------------------------------------------------------------------------- mock templates
@api_view(["GET", "POST"])
def mock_templates(request):
    """Reusable mock structures. Everyone can see them; any faculty may add one for others to reuse."""
    if request.method == "POST":
        d = request.data
        crit = d.get("criteria") or []
        if not (d.get("name") or "").strip() or not crit:
            raise ValidationError({"detail": "name and at least one criterion are required"})
        with transaction.atomic():
            t = MockTemplate.objects.create(name=d["name"].strip(), created_by=request.user)
            for i, c in enumerate(crit):
                if dec(c["max_marks"], "max_marks") <= 0:
                    raise ValidationError({"detail": "criteria max marks must be positive"})
                TemplateCriterion.objects.create(template=t, group=c["group"], name=c["name"],
                                                 max_marks=dec(c["max_marks"]), order=i)
    qs = MockTemplate.objects.prefetch_related("criteria").select_related("created_by")
    out = [{"id": t.id, "name": t.name,
            "created_by": (t.created_by.get_full_name() or t.created_by.get_username()) if t.created_by else "",
            "criteria": [{"group": c.group, "name": c.name, "max_marks": c.max_marks} for c in t.criteria.all()]}
           for t in qs]
    return Response(out, status=201 if request.method == "POST" else 200)


# --------------------------------------------------------------------------- dashboard
@api_view(["GET"])
def dashboard(request):
    qs = Batch.objects.filter(status="active").select_related("course", "faculty")
    if not is_manager(request.user):
        qs = qs.filter(faculty=request.user)
    out = []
    for b in qs:
        recs = AttendanceRecord.objects.filter(enrollment__batch=b, enrollment__is_active=True)
        total = recs.count()
        present = recs.filter(status__in=["P", "L"]).count()
        last = AttendanceRecord.objects.filter(enrollment__batch=b).order_by("-date").values_list("date", flat=True).first()
        out.append({"id": b.id, "code": b.code, "course": b.course.name if b.course else "",
                    "faculty": (b.faculty.get_full_name() or b.faculty.get_username()) if b.faculty else "",
                    "slot_no": b.slot_no, "active_students": b.enrollments.filter(is_active=True).count(),
                    "attendance_percent": pct(present, total), "last_attendance": last,
                    "syllabus_done": b.syllabus.filter(status="completed").count(),
                    "syllabus_total": b.syllabus.count()})
    return Response(out)
