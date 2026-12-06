from django.contrib import admin

from . import models

for m in (models.Profile, models.Course, models.Holiday, models.Batch, models.Student, models.Enrollment,
          models.SyllabusItem, models.Exam, models.MonthlyOverride, models.MockTemplate):
    admin.site.register(m)
