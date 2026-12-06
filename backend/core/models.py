from django.conf import settings
from django.db import models
from django.db.models import Q

# Fixed daily slots (a faculty teaches at most one batch per slot).
SLOT_TIMES = {
    1: ("09:00", "10:30"),
    2: ("10:45", "12:15"),
    3: ("12:15", "13:45"),
    4: ("14:15", "15:45"),
    5: ("16:00", "17:30"),
}
SLOT_CHOICES = [(n, f"Slot {n} ({a}-{b})") for n, (a, b) in SLOT_TIMES.items()]


class Profile(models.Model):
    class Role(models.TextChoices):
        TECH_HEAD = "tech_head", "Technical Head"
        LEAD = "lead", "Faculty Operational Lead"
        FACULTY = "faculty", "Faculty"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.FACULTY)
    phone = models.CharField(max_length=40, blank=True)
    # set when a manager issues a temporary password; the user must choose their own before doing anything else
    must_change_password = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.get_username()} ({self.role})"


class PasswordResetRequest(models.Model):
    """'Forgot password' request, shown to the Lead/Technical Head in Admin > Faculty."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reset_requests")
    requested_at = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-requested_at"]


class Course(models.Model):
    name = models.CharField(max_length=120, unique=True)
    duration_months = models.PositiveIntegerField(default=6)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class SyllabusTemplateItem(models.Model):
    """The master syllabus of a course; copied into every new batch of that course."""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="template")
    order = models.PositiveIntegerField()
    module = models.CharField(max_length=150, blank=True)
    session_no = models.PositiveIntegerField(null=True, blank=True)
    title = models.CharField(max_length=250)

    class Meta:
        ordering = ["course", "order"]
        unique_together = [("course", "order")]


class Holiday(models.Model):
    date = models.DateField(unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["date"]


class Batch(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"

    code = models.CharField(max_length=40, unique=True)  # e.g. CAM26-42
    course = models.ForeignKey(Course, null=True, blank=True, on_delete=models.PROTECT, related_name="batches")
    faculty = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="batches")
    slot_no = models.PositiveSmallIntegerField(choices=SLOT_CHOICES, null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)  # planned end (start + course duration)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")

    class Meta:
        ordering = ["slot_no", "code"]
        verbose_name_plural = "batches"
        constraints = [
            # one active batch per faculty per slot
            models.UniqueConstraint(
                fields=["faculty", "slot_no"], name="one_active_batch_per_faculty_slot",
                condition=Q(status="active", faculty__isnull=False, slot_no__isnull=False)),
        ]

    def __str__(self):
        return self.code


class Student(models.Model):
    # Email is the unique key because names are spelled differently across sheets.
    name = models.CharField(max_length=150)
    email = models.EmailField(null=True, blank=True, unique=True)
    phone = models.CharField(max_length=40, blank=True)
    parent_phone = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    """A student's stay in ONE batch. Moving batches creates a new enrollment linked via `previous`."""

    class EndReason(models.TextChoices):
        NONE = "", "Still enrolled"
        SPLIT = "split", "Moved by batch split"
        TRANSFER = "transfer", "Transferred"
        DROP = "drop", "Dropped"
        COMPLETED = "completed", "Completed"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="enrollments")
    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name="enrollments")
    track = models.CharField(max_length=80, blank=True)  # DSML / Python Fullstack + AI ...
    mode = models.CharField(max_length=20, blank=True)  # Offline / Online / Recording
    note = models.CharField(max_length=120, blank=True)  # e.g. "Placed [Recording]"
    is_active = models.BooleanField(default=True)
    joined_on = models.DateField(null=True, blank=True)
    left_on = models.DateField(null=True, blank=True)
    end_reason = models.CharField(max_length=10, choices=EndReason.choices, blank=True, default="")
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="next")
    # True for a batch split (history follows the student); False for an ordinary transfer.
    carry_over = models.BooleanField(default=False)

    class Meta:
        unique_together = [("student", "batch")]
        ordering = ["student__name"]

    def __str__(self):
        return f"{self.student} @ {self.batch.code}"


class AttendanceRecord(models.Model):
    class Status(models.TextChoices):
        PRESENT = "P", "Present"
        LATE = "L", "Late"
        ABSENT = "A", "Absent"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField(db_index=True)
    status = models.CharField(max_length=1, choices=Status.choices)

    class Meta:
        unique_together = [("enrollment", "date")]
        ordering = ["date"]


class SyllabusItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"

    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name="syllabus")
    order = models.PositiveIntegerField()
    module = models.CharField(max_length=150, blank=True)
    session_no = models.PositiveIntegerField(null=True, blank=True)
    title = models.CharField(max_length=250)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    completed_on = models.DateField(null=True, blank=True)
    remarks = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["batch", "order"]
        unique_together = [("batch", "order")]


class Exam(models.Model):
    class Kind(models.TextChoices):
        WEEKLY = "weekly", "Weekly exam"
        MOCK = "mock", "Mock interview"

    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name="exams")
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.WEEKLY)
    date = models.DateField(null=True, blank=True)
    # Weekly: the faculty chooses this. Mock: kept equal to the sum of the criteria.
    max_marks = models.DecimalField(max_digits=6, decimal_places=2, default=25)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["batch", "date", "id"]


class ExamCriterion(models.Model):
    """One scored line of a mock, e.g. Technical / OOPs / 2 marks."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="criteria")
    group = models.CharField(max_length=40)  # Technical / Communication
    name = models.CharField(max_length=80)
    max_marks = models.DecimalField(max_digits=5, decimal_places=2)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["exam", "order", "id"]


class ExamMark(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="marks")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="exam_marks")
    marks = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)  # weekly total
    absent = models.BooleanField(default=False)
    remark = models.CharField(max_length=120, blank=True)

    class Meta:
        unique_together = [("exam", "enrollment")]


class CriterionMark(models.Model):
    criterion = models.ForeignKey(ExamCriterion, on_delete=models.CASCADE, related_name="marks")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="criterion_marks")
    marks = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        unique_together = [("criterion", "enrollment")]


class MockTemplate(models.Model):
    """A reusable mock structure. Any faculty can create one and others can reuse it."""
    name = models.CharField(max_length=120)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["name"]


class TemplateCriterion(models.Model):
    template = models.ForeignKey(MockTemplate, on_delete=models.CASCADE, related_name="criteria")
    group = models.CharField(max_length=40)
    name = models.CharField(max_length=80)
    max_marks = models.DecimalField(max_digits=5, decimal_places=2)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["template", "order", "id"]


class MonthlyOverride(models.Model):
    """A manual status that always wins over the automatic 60% rule."""

    class Status(models.TextChoices):
        COMPLETED = "Completed"
        ATT_SHORT = "Att. Short"
        TRANSFER = "Transfer"
        DROP = "Drop"
        PAUSED = "Paused Course"
        NOT_RESPONDED = "Not Responded"
        PLACED = "Placed"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="overrides")
    year = models.PositiveIntegerField()
    month = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices)

    class Meta:
        unique_together = [("enrollment", "year", "month")]
        ordering = ["year", "month"]
