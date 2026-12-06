"""Business rules.

Attendance / monthly report
  * Late counts as present.
  * Monthly status: attendance % > 60 -> "Completed", otherwise "Att. Short"
    (exactly 60% therefore gives "Att. Short"; flip ATT_THRESHOLD_INCLUSIVE to change).
  * A manual override (Transfer, Drop, Paused Course, Not Responded, Placed ...) always wins.
  * Overall attendance is pooled: total present days / total marked days - NOT the mean of monthly %.
  * History follows a student through a batch SPLIT (carry_over=True) but NOT through an ordinary
    transfer (carry_over=False): the old batch's attendance stays on file for reference only.

Batch operations: split_batch, transfer_student (both transactional).
"""
from collections import defaultdict
from datetime import date as date_cls
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q

from .models import (
    AttendanceRecord, Batch, Course, Enrollment, MonthlyOverride, SyllabusItem, SyllabusTemplateItem,
)

THRESHOLD = Decimal("60")
ATT_THRESHOLD_INCLUSIVE = False  # True -> exactly 60% counts as Completed
PRESENT_CODES = {"P", "L"}


class RuleError(Exception):
    """A business-rule violation that should reach the user as a 400 message."""


def pct(present: int, total: int):
    if not total:
        return None
    return (Decimal(present) * 100 / Decimal(total)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def auto_status(percentage):
    if percentage is None:
        return ""
    if percentage > THRESHOLD or (ATT_THRESHOLD_INCLUSIVE and percentage == THRESHOLD):
        return "Completed"
    return "Att. Short"


# --------------------------------------------------------------------- history chain
def history_ids(enrollments):
    """{enrollment_id: [own id, carried-over predecessor ids ...]} following carry_over links."""
    by_id = {e.id: e for e in enrollments}
    chains = {}
    for e in enrollments:
        ids, cur, seen = [e.id], e, {e.id}
        while cur.carry_over and cur.previous_id and cur.previous_id not in seen:
            if cur.previous_id not in by_id:
                by_id[cur.previous_id] = Enrollment.objects.get(pk=cur.previous_id)
            cur = by_id[cur.previous_id]
            ids.append(cur.id)
            seen.add(cur.id)
        chains[e.id] = ids
    return chains


def batch_report(batch):
    """Return {'months': [(y, m), ...], 'rows': [...]} for every enrollment in the batch."""
    enrollments = list(Enrollment.objects.filter(batch=batch).select_related("student"))
    chains = history_ids(enrollments)
    all_ids = {i for ids in chains.values() for i in ids}
    counts = defaultdict(lambda: [0, 0])  # (enrollment_id, y, m) -> [present, total]
    months = set()
    for eid, d, st in AttendanceRecord.objects.filter(enrollment_id__in=all_ids).values_list(
        "enrollment_id", "date", "status"
    ):
        counts[(eid, d.year, d.month)][1] += 1
        if st in PRESENT_CODES:
            counts[(eid, d.year, d.month)][0] += 1
        months.add((d.year, d.month))
    overrides = {}
    for eid, y, m, s in MonthlyOverride.objects.filter(enrollment__batch=batch).values_list(
        "enrollment_id", "year", "month", "status"
    ):
        overrides[(eid, y, m)] = s
        months.add((y, m))
    months = sorted(months)

    rows = []
    for e in enrollments:
        tp = tt = 0
        cells = []
        for y, m in months:
            p = t = 0
            for cid in chains[e.id]:
                cp, ct = counts.get((cid, y, m), (0, 0))
                p += cp
                t += ct
            tp += p
            tt += t
            percentage = pct(p, t)
            override = overrides.get((e.id, y, m))
            cells.append({
                "year": y, "month": m, "present": p, "total": t, "percentage": percentage,
                "auto_status": auto_status(percentage), "override": override or "",
                "status": override or auto_status(percentage),
            })
        rows.append({
            "enrollment_id": e.id, "name": e.student.name, "email": e.student.email or "",
            "track": e.track, "mode": e.mode, "note": e.note, "is_active": e.is_active,
            "end_reason": e.end_reason, "present": tp, "total": tt,
            "overall_percentage": pct(tp, tt), "months": cells,
        })
    return {"months": months, "rows": rows}


# --------------------------------------------------------------------- slots
def check_slot_free(faculty, slot_no, exclude_batch_id=None):
    if faculty is None or not slot_no:
        return
    clash = Batch.objects.filter(faculty=faculty, slot_no=slot_no, status="active")
    if exclude_batch_id:
        clash = clash.exclude(pk=exclude_batch_id)
    c = clash.first()
    if c:
        raise RuleError(f"{faculty.get_username()} already teaches {c.code} in slot {slot_no}")


def free_slots(faculty):
    used = set(Batch.objects.filter(faculty=faculty, status="active").values_list("slot_no", flat=True))
    return [n for n in range(1, 6) if n not in used]


# --------------------------------------------------------------------- syllabus
def copy_template_to_batch(batch):
    """Give a new batch its own editable copy of the course's master syllabus."""
    if not batch.course_id or batch.syllabus.exists():
        return 0
    items = [SyllabusItem(batch=batch, order=t.order, module=t.module, session_no=t.session_no, title=t.title)
             for t in SyllabusTemplateItem.objects.filter(course_id=batch.course_id)]
    SyllabusItem.objects.bulk_create(items)
    return len(items)


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    return date_cls(year, month, day)


# --------------------------------------------------------------------- split / transfer
@transaction.atomic
def split_batch(parent, new_code, course, faculty, slot_no, enrollment_ids, start_date=None):
    """Move the chosen students into a NEW batch; the parent keeps everyone else.

    History (attendance, marks) follows the moved students (carry_over=True).
    The new batch gets its own syllabus: the new course's master syllabus, with sessions the parent
    has already completed marked completed too (same session number), then it runs independently.
    """
    if Batch.objects.filter(code=new_code).exists():
        raise RuleError(f"Batch code {new_code} already exists")
    check_slot_free(faculty, slot_no)
    chosen = list(parent.enrollments.filter(id__in=enrollment_ids, is_active=True).select_related("student"))
    if not chosen or len(chosen) != len(set(enrollment_ids)):
        raise RuleError("Choose active students that belong to this batch")
    start = start_date or date_cls.today()
    child = Batch.objects.create(
        code=new_code, course=course, faculty=faculty, slot_no=slot_no, start_date=start,
        end_date=add_months(start, course.duration_months) if course else None, parent=parent)
    copy_template_to_batch(child)
    if not child.syllabus.exists():  # no master syllabus yet -> start from the parent's
        for it in parent.syllabus.all():
            SyllabusItem.objects.create(batch=child, order=it.order, module=it.module,
                                        session_no=it.session_no, title=it.title)
    done = set(parent.syllabus.filter(status="completed").values_list("session_no", flat=True))
    for it in child.syllabus.filter(session_no__in=done):
        it.status, it.completed_on = "completed", parent.syllabus.filter(session_no=it.session_no).values_list(
            "completed_on", flat=True).first()
        it.save()
    for old in chosen:
        Enrollment.objects.create(
            student=old.student, batch=child, track=old.track, mode=old.mode, note=old.note,
            joined_on=start, previous=old, carry_over=True)
        old.is_active, old.left_on, old.end_reason = False, start, "split"
        old.save()
    return child


@transaction.atomic
def transfer_student(enrollment, to_batch, on_date=None):
    """Ordinary move to another batch: a fresh start (history stays on file but does not carry over)."""
    if enrollment.batch_id == to_batch.id:
        raise RuleError("Student is already in that batch")
    if not enrollment.is_active:
        raise RuleError("Student is not active in the source batch")
    when = on_date or date_cls.today()
    new = Enrollment.objects.filter(student=enrollment.student, batch=to_batch).first()
    if new:  # coming back to a batch they were in before
        new.is_active, new.left_on, new.end_reason = True, None, ""
        new.previous, new.carry_over, new.joined_on = enrollment, False, when
        new.save()
    else:
        new = Enrollment.objects.create(
            student=enrollment.student, batch=to_batch, track=enrollment.track, mode=enrollment.mode,
            joined_on=when, previous=enrollment, carry_over=False)
    enrollment.is_active, enrollment.left_on, enrollment.end_reason = False, when, "transfer"
    enrollment.save()
    MonthlyOverride.objects.update_or_create(
        enrollment=enrollment, year=when.year, month=when.month, defaults={"status": "Transfer"})
    return new
