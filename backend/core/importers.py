"""Importers for the trainer's existing Google-Sheet text exports.

Each academic file has "## Sheet name: X" sections. We read:
  Student Data / StudentData -> students + enrollments
  Syllabus / Syllubus        -> syllabus items (+ completion status)
  Attendance                 -> daily P/L/A records, month by month
  Weekly Exams               -> exams + marks
The Master Data file ("Sujith" tab) supplies manual monthly statuses and notes.
"""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .models import (
    AttendanceRecord, Batch, Course, Enrollment, Exam, ExamMark, MonthlyOverride, Student, SyllabusItem,
    SyllabusTemplateItem,
)

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
AUTO_STATUSES = {"completed", "att. short", "att.short", "att short"}
MANUAL_MAP = {
    "transfer": "Transfer", "drop": "Drop", "paused course": "Paused Course",
    "not responded": "Not Responded", "placed": "Placed",
}

# batch code -> (slot label, master-data slot token, academic file prefix)
BATCHES = {
    "CAM26-54": ("Slot 1", "slot 1", "SLOT1"),
    "CAM26-42": ("Slot 2", "slot 2", "SLOT2"),
    "CAM26-38": ("Slot 3", "slot 3", "SLOT3"),
    "CAM26-30": ("Slot 5", "slot 5", "SLOT5"),
}
# the course each imported batch belongs to (Slot 1 runs the React syllabus, the others the Django one)
BATCH_COURSE = {
    "CAM26-54": ("Python React with AI", 6),
    "CAM26-42": ("Python Full Stack + DSML", 6),
    "CAM26-38": ("Python Full Stack + DSML", 6),
    "CAM26-30": ("Python Full Stack + DSML", 6),
}


def norm_name(s):
    s = re.sub(r"\(.*?\)", " ", s or "").lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def norm_email(s):
    s = (s or "").strip().lower().replace(" ", "")
    return s or None


def split_sections(text):
    sections, name, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^## Sheet name:\s*(.*?)\s*$", line)
        if m:
            if name is not None:
                sections[name] = "\n".join(buf)
            name, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if name is not None:
        sections[name] = "\n".join(buf)
    return sections


def rows_of(section_text):
    return list(csv.reader(io.StringIO(section_text)))


def cell(row, i):
    return row[i].strip() if i < len(row) else ""


def find_section(sections, *prefixes):
    for name, body in sections.items():
        if any(name.lower().startswith(p) for p in prefixes):
            return body
    return None


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def to_decimal(s):
    m = re.match(r"^\s*(\d+(?:\.\d+)?)", s or "")
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:
        return None


# ---------------------------------------------------------------- students
def import_students(batch, sections, report):
    body = find_section(sections, "student data", "studentdata")
    if body is None:
        return
    rows = rows_of(body)
    header = [h.strip().lower().replace("\n", " ") for h in rows[0]]

    def idx(*keys):
        for k in keys:
            for i, h in enumerate(header):
                if h.startswith(k):
                    return i
        return None

    i_name, i_mail = idx("name"), idx("mail", "email")
    i_ph, i_par = idx("contact"), idx("parent")
    i_mode, i_course = idx("mode"), idx("course")
    for r in rows[1:]:
        name = cell(r, i_name)
        if not name:
            continue
        get_or_create_enrollment(
            batch, name, norm_email(cell(r, i_mail)) if i_mail is not None else None,
            phone=cell(r, i_ph) if i_ph is not None else "",
            parent=cell(r, i_par) if i_par is not None else "",
            mode=cell(r, i_mode) if i_mode is not None else "",
            track=cell(r, i_course) if i_course is not None else "",
        )
        report["students"] += 1


def get_or_create_enrollment(batch, name, email=None, phone="", parent="", mode="", track=""):
    name = re.sub(r"\s+", " ", name).strip()
    student = None
    if email:
        student = Student.objects.filter(email=email).first()
    if student is None:
        # match by normalised name inside this batch
        for e in Enrollment.objects.filter(batch=batch).select_related("student"):
            if norm_name(e.student.name) == norm_name(name):
                student = e.student
                break
    if student is None:
        student = Student.objects.create(name=name, email=email, phone=phone, parent_phone=parent)
    else:
        changed = False
        if email and not student.email:
            student.email, changed = email, True
        if phone and not student.phone:
            student.phone, changed = phone, True
        if parent and not student.parent_phone:
            student.parent_phone, changed = parent, True
        if changed:
            student.save()
    enr, created = Enrollment.objects.get_or_create(
        student=student, batch=batch, defaults={"mode": mode, "track": track})
    if not created:
        for f, v in (("mode", mode), ("track", track)):
            if v and not getattr(enr, f):
                setattr(enr, f, v)
        enr.save()
    return enr


def enrollment_by_name(batch, name, cache):
    key = norm_name(name)
    if key in cache:
        return cache[key]
    enr = None
    for e in Enrollment.objects.filter(batch=batch).select_related("student"):
        if norm_name(e.student.name) == key:
            enr = e
            break
    cache[key] = enr
    return enr


# ---------------------------------------------------------------- syllabus
def import_syllabus(batch, sections, report):
    body = find_section(sections, "syllabus", "syllubus")
    if body is None:
        return
    rows = rows_of(body)
    hdr = next((r for r in rows if r and r[0].strip().lower() == "module"), None)
    if hdr is None:
        return
    h = [c.strip().lower() for c in hdr]
    i_status = h.index("status") if "status" in h else None
    i_date = h.index("date") if "date" in h else None
    # Some sheets (Slot 2) keep Date/Status in later columns with no usable header
    module, order = "", 0
    SyllabusItem.objects.filter(batch=batch).delete()
    for r in rows:
        m = re.match(r"^session\s*(\d+)$", cell(r, 1), re.I)
        if not m:
            continue
        if cell(r, 0):
            module = re.sub(r"\s+", " ", cell(r, 0))
        order += 1
        status_txt = cell(r, i_status).lower() if i_status is not None else ""
        if not status_txt and len(r) > 13:
            status_txt = cell(r, 13).lower()
        done = status_txt.startswith("complete")
        d = None
        if done:
            d = parse_date(cell(r, i_date)) if i_date is not None else None
            d = d or parse_date(cell(r, 11))
        SyllabusItem.objects.create(
            batch=batch, order=order, module=module, session_no=int(m.group(1)),
            title=re.sub(r"\s+", " ", cell(r, 2)),
            status="completed" if done else "pending", completed_on=d)
        report["syllabus"] += 1


# -------------------------------------------------------------- attendance
def import_attendance(batch, sections, report):
    body = find_section(sections, "attendance")
    if body is None:
        return
    rows = rows_of(body)
    AttendanceRecord.objects.filter(enrollment__batch=batch).delete()
    cache, i, n = {}, 0, len(rows)
    month = year = None
    while i < n:
        r = rows[i]
        if cell(r, 0) == "Month" and cell(r, 1)[:3].lower() in MONTHS:
            month = MONTHS[cell(r, 1)[:3].lower()]
        elif cell(r, 0) == "Year" and cell(r, 1).isdigit():
            year = int(cell(r, 1))
        elif cell(r, 0).startswith("Sl No") and month and year:
            days_row = rows[i + 1]
            day_cols = [(c, int(v)) for c, v in enumerate(days_row) if c >= 2 and v.strip().isdigit()]
            i += 2
            while i < n and not cell(rows[i], 0).startswith("Month"):
                row = rows[i]
                i += 1
                if not cell(row, 0).isdigit():
                    continue
                enr = enrollment_by_name(batch, cell(row, 1), cache)
                if enr is None:
                    enr = get_or_create_enrollment(batch, cell(row, 1))
                    cache[norm_name(cell(row, 1))] = enr
                    report["warnings"].append(
                        f"{batch.code}: '{cell(row, 1)}' not in Student Data - created without email")
                for c, day in day_cols:
                    v = cell(row, c).upper()
                    if v in ("P", "L", "A"):
                        try:
                            AttendanceRecord.objects.update_or_create(
                                enrollment=enr, date=date(year, month, day), defaults={"status": v})
                            report["attendance"] += 1
                        except ValueError:
                            pass
            month = year = None
            continue
        i += 1


# ------------------------------------------------------------------- exams
def import_exams(batch, sections, report):
    body = find_section(sections, "weekly exams")
    if body is None:
        return
    rows = rows_of(body)
    if not rows or len(rows[0]) < 3:
        return
    Exam.objects.filter(batch=batch).delete()
    cache, exams = {}, {}
    for c, head in enumerate(rows[0]):
        if c < 2 or not head.strip():
            continue
        d = parse_date(head.strip().split("\n")[0])
        label = " ".join(head.split("\n")[1:]).strip() or f"Weekly Exam {len(exams) + 1}"
        mx = re.search(r"\((\d+)\)", head)
        exams[c] = (d, label, Decimal(mx.group(1)) if mx else None)
    objs = {}
    for c, (d, label, mx) in exams.items():
        vals = [to_decimal(cell(r, c)) for r in rows[1:]]
        vals = [v for v in vals if v is not None]
        if mx is None:
            mx = Decimal(50) if vals and max(vals) > 25 else Decimal(25)
            report["warnings"].append(
                f"{batch.code}: exam '{label}' has no stated max marks - assumed {mx}; edit in the app")
        objs[c] = Exam.objects.create(batch=batch, name=label, date=d, max_marks=mx)
    for r in rows[1:]:
        name = cell(r, 1)
        if not name:
            continue
        enr = enrollment_by_name(batch, name, cache)
        if enr is None:
            report["warnings"].append(f"{batch.code}: exam row '{name}' matches no student - skipped")
            continue
        for c, exam in objs.items():
            raw = cell(r, c)
            if not raw:
                continue
            absent = raw.lower().startswith("not att")
            marks = None if absent else to_decimal(raw)
            if marks is None and not absent:
                continue
            ExamMark.objects.update_or_create(
                exam=exam, enrollment=enr,
                defaults={"marks": marks, "absent": absent,
                          "remark": raw if re.search(r"[A-Za-z]", raw) and not absent else ""})
            report["marks"] += 1


# -------------------------------------------------------- master data tab
def import_master(master_text, report):
    sections = split_sections(master_text)
    body = next((b for n, b in sections.items() if n.strip().lower() == "sujith"), None)
    if body is None:
        report["warnings"].append("Master Data: 'Sujith' tab not found")
        return
    slot_to_batch = {v[1]: code for code, v in BATCHES.items()}
    cols = None
    for r in rows_of(body):
        if any(c.strip().lower().startswith("student name") for c in r):
            cols = {c.strip(): i for i, c in enumerate(r)}
            month_cols = {}
            for name, i in cols.items():
                m = re.match(r"^([A-Za-z]{3})\w*\s+(\d{4})$", name)
                if m and m.group(1).lower() in MONTHS:
                    month_cols[i] = (int(m.group(2)), MONTHS[m.group(1).lower()])
            continue
        if cols is None:
            continue
        slot_idx = 0
        slot = None
        # Slot appears either in col 0 ("Slot 2") or col 1 ("SLOT 5" when columns are swapped)
        for c in (cell(r, 0), cell(r, 1)):
            if re.match(r"^slot\s*\d+$", c, re.I):
                slot = re.sub(r"\s+", " ", c.lower())
        code = slot_to_batch.get(slot)
        if not code:
            continue
        batch = Batch.objects.filter(code=code).first()
        if batch is None:
            continue
        name = cell(r, cols.get("Student Name", 2))
        email = norm_email(cell(r, cols.get("Mail Id", 5)))
        enr = None
        if email:
            enr = Enrollment.objects.filter(batch=batch, student__email=email).first()
        if enr is None:
            enr = enrollment_by_name(batch, name, {})
        if enr is None:
            report["warnings"].append(f"Master: {code} '{name}' not found in academic sheet - skipped")
            continue
        att = cell(r, cols.get("Attendance", 6))
        note = re.search(r"\((.*)\)", att)
        if note:
            enr.note = note.group(1)[:120]
        for i, (y, m) in month_cols.items():
            v = cell(r, i).lower()
            if v in MANUAL_MAP:
                MonthlyOverride.objects.update_or_create(
                    enrollment=enr, year=y, month=m, defaults={"status": MANUAL_MAP[v]})
                report["overrides"] += 1
                if v in ("transfer", "drop"):
                    enr.is_active = False
                    enr.end_reason = v
        enr.save()


def blank_report():
    return {"students": 0, "syllabus": 0, "attendance": 0, "marks": 0, "overrides": 0, "warnings": []}


def import_academic_file(code, text, report):
    slot, _, _ = BATCHES[code]
    cname, months = BATCH_COURSE[code]
    course, _ = Course.objects.get_or_create(name=cname, defaults={"duration_months": months})
    batch, _ = Batch.objects.get_or_create(
        code=code, defaults={"slot_no": int(slot.split()[1]), "course": course})
    sections = split_sections(text)
    import_students(batch, sections, report)
    import_syllabus(batch, sections, report)
    if not course.template.exists():  # first imported batch of a course provides its master syllabus
        for it in batch.syllabus.all():
            SyllabusTemplateItem.objects.create(course=course, order=it.order, module=it.module,
                                                session_no=it.session_no, title=it.title)
    import_attendance(batch, sections, report)
    import_exams(batch, sections, report)
    return batch
