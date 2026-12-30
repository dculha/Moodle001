"""The gradebook as an Excel file, with the same grades and totals as the page."""

import re
from decimal import Decimal
from io import BytesIO

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from courses.policy import require_manage

from .services import get_gradebook

# Shown after the number, so that the cell still holds a number. With "General"
# instead of "0.00", some programs leave the text out.
NOT_RELEASED = '0.00" (not released)"'
# Not allowed in the file. With one of them, no program could open it. The first two
# are missing from the list of openpyxl.
FORBIDDEN = re.compile(f"[\ufffe\uffff]|{ILLEGAL_CHARACTERS_RE.pattern}")
HIGHLIGHT = PatternFill("solid", fgColor="FFF2CC")


def export_gradebook(actor, course_id):
    """Return a file name and the contents."""
    course, _ = require_manage(actor, course_id)
    gradebook = get_gradebook(actor, course_id)
    now = timezone.localtime()
    workbook = Workbook()
    _fill_grades(workbook.active, gradebook)
    _fill_notes(workbook.create_sheet(), gradebook, course, now)
    contents = BytesIO()
    workbook.save(contents)
    code = re.sub(r"[^\w-]+", "-", course.code)
    return f"{code}-grades-{now:%Y-%m-%d}.xlsx", contents.getvalue()


def _add_text(sheet, row, column, text, *, bold=False):
    """Users choose names and titles, so these must never become formulas, also
    not when someone edits the cell later."""
    cell = sheet.cell(row, column, FORBIDDEN.sub("", text))
    cell.data_type = "s"
    cell.quotePrefix = True
    cell.font = Font(bold=bold)
    cell.alignment = Alignment(wrap_text=True, vertical="top")
    return cell


def _fill_grades(sheet, gradebook):
    sheet.title = "Grades"
    columns, rows = gradebook["columns"], gradebook["rows"]
    headings = ["Name", "Email", "Status", *map(_describe, columns), "Total"]
    for number, heading in enumerate(headings, 1):
        _add_text(sheet, 1, number, heading, bold=True)
        sheet.column_dimensions[get_column_letter(number)].width = 30 if number < 3 else 20
    for number, row in enumerate(rows, 2):
        enrolment = row["enrolment"]
        _add_text(sheet, number, 1, enrolment.user.name)
        _add_text(sheet, number, 2, enrolment.user.email)
        _add_text(sheet, number, 3, "Enrolled" if enrolment.is_active else "Unenrolled")
        for position, cell in enumerate(row["cells"], 4):
            added = sheet.cell(number, position, cell.points)
            if _is_unreleased(cell):
                added.number_format, added.fill = NOT_RELEASED, HIGHLIGHT
        if row["total"]:
            total = sheet.cell(number, len(headings), row["total"].percentage / Decimal(100))
            total.number_format = "0.0%"
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions


def _describe(column):
    lines = [column.item.title, f"Maximum {column.work.max_points}"]
    if column.category:
        lines.append(column.category.name)
    if not column.is_visible:
        lines.append("Hidden from students")
    return "\n".join(lines)


def _is_unreleased(cell):
    return cell.grade is not None and cell.grade.released_at is None


def _fill_notes(sheet, gradebook, course, now):
    sheet.title = "Notes"
    for letter in "ABCD":
        sheet.column_dimensions[letter].width = 40
    notes = [
        ("Course", str(course)),
        ("Exported", f"{now:%Y-%m-%d %H:%M} ({timezone.get_current_timezone_name()})"),
        (
            "Total",
            "Counts released grades and quiz scores, and leaves out what is hidden from "
            "students. The total does not change when you change this file.",
        ),
    ]
    if gradebook["categories"]:
        notes.append(("Weights", ", ".join(map(str, gradebook["categories"]))))
    if gradebook["left_out"]:
        titles = ", ".join(column.item.title for column in gradebook["left_out"])
        notes.append(("No grade category, so not in the total", titles))
    for number, (label, text) in enumerate(notes, 1):
        _add_text(sheet, number, 1, label, bold=True)
        _add_text(sheet, number, 2, text)

    unreleased = [
        (row["enrolment"].user, cell)
        for row in gradebook["rows"]
        for cell in row["cells"]
        if _is_unreleased(cell)
    ]
    start = len(notes) + 2
    _add_text(sheet, start, 1, "Not released to students", bold=True)
    if not unreleased:
        _add_text(sheet, start, 2, "None")
        return
    for number, heading in enumerate(["Name", "Email", "Assignment", "Points"], 1):
        _add_text(sheet, start + 1, number, heading, bold=True)
    for number, (user, cell) in enumerate(unreleased, start + 2):
        _add_text(sheet, number, 1, user.name)
        _add_text(sheet, number, 2, user.email)
        _add_text(sheet, number, 3, cell.column.item.title)
        sheet.cell(number, 4, cell.points)
