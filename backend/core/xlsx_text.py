"""Convert a downloaded Google-Sheets .xlsx into the same text layout the importers read."""
import csv
import io
from datetime import date, datetime

from openpyxl import load_workbook


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def xlsx_to_text(path):
    wb = load_workbook(path, data_only=True, read_only=True)
    parts = []
    for ws in wb.worksheets:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        for row in ws.iter_rows(values_only=True):
            cells = [_fmt(c) for c in row]
            while cells and cells[-1] == "":
                cells.pop()
            w.writerow(cells)
        parts.append(f"## Sheet name: {ws.title}\n{buf.getvalue()}")
    return "\n".join(parts)
