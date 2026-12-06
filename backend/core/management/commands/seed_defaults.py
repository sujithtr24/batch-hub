from django.core.management.base import BaseCommand

from core.models import Course, MockTemplate, TemplateCriterion

# Durations are starting values taken from the batch dates in the Master sheet - edit them in the app.
COURSES = [
    ("Python Full Stack + DSML", 6), ("Python React with AI", 6), ("MERN Stack", 6),
    ("Software Testing", 4), ("Data Analytics with AI", 5), ("Digital Marketing", 4),
    ("HA and HR", 6),
]

# Suggested mock structure (each side totals 10, matching the current "Mock Tech / Soft Skills" scale).
SUGGESTED = {
    "Suggested - Python mock (Technical + Communication)": [
        ("Technical", "Basic understanding", 2), ("Technical", "Theoretical knowledge", 2),
        ("Technical", "OOPs", 2), ("Technical", "Practical / coding", 4),
        ("Communication", "Clarity of speech", 3), ("Communication", "Confidence", 3),
        ("Communication", "Fluency", 2), ("Communication", "Body language", 2),
    ],
}


class Command(BaseCommand):
    help = "Create the default course list and a suggested mock-interview structure (safe to re-run)."

    def handle(self, **opts):
        for name, months in COURSES:
            Course.objects.get_or_create(name=name, defaults={"duration_months": months})
        for name, crit in SUGGESTED.items():
            t, created = MockTemplate.objects.get_or_create(name=name)
            if created:
                for i, (g, n, m) in enumerate(crit):
                    TemplateCriterion.objects.create(template=t, group=g, name=n, max_marks=m, order=i)
        self.stdout.write(self.style.SUCCESS("Defaults ready"))
