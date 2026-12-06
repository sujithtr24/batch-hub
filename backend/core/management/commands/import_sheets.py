import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Batch
from core.importers import BATCHES, blank_report, import_academic_file, import_master
from core.xlsx_text import xlsx_to_text


def read_any(path):
    if path.lower().endswith(".xlsx"):
        return xlsx_to_text(path)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def find(directory, prefix):
    for name in sorted(os.listdir(directory)):
        low = name.lower()
        if low.startswith(prefix.lower()) and low.endswith((".xlsx", ".txt")) and not name.startswith("~$"):
            return os.path.join(directory, name)
    return None


class Command(BaseCommand):
    help = ("Import SLOT1/2/3/5 academic sheets and the Master Data file from a folder. "
            "Files may be .xlsx (downloaded from Google Sheets) or the .txt exports.")

    def add_arguments(self, parser):
        parser.add_argument("directory")
        parser.add_argument("--faculty", help="username of the faculty who teaches these four batches")

    @transaction.atomic
    def handle(self, directory, **opts):
        report = blank_report()
        faculty = None
        if opts.get("faculty"):
            faculty = User.objects.filter(username=opts["faculty"]).first()
            if faculty is None:
                raise CommandError(f"No user named '{opts['faculty']}' - create the login first")
        for code, (_, _, prefix) in BATCHES.items():
            path = find(directory, prefix)
            if not path:
                self.stdout.write(self.style.WARNING(f"No file starting with '{prefix}' for {code}"))
                continue
            self.stdout.write(f"{code}: {os.path.basename(path)}")
            import_academic_file(code, read_any(path), report)
        if faculty:
            Batch.objects.filter(code__in=BATCHES).update(faculty=faculty)
        master = find(directory, "Master")
        if master:
            self.stdout.write(f"Master: {os.path.basename(master)}")
            import_master(read_any(master), report)
        else:
            self.stdout.write(self.style.WARNING("No file starting with 'Master' (Master Data) found"))
        warnings = report.pop("warnings")
        self.stdout.write(self.style.SUCCESS(f"Imported: {report}"))
        for w in warnings:
            self.stdout.write(self.style.WARNING(w))
