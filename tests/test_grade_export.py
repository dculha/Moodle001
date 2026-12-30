"""UC-22 acceptance criteria, including who may not download grades."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from helpers import make_user, url
from openpyxl import load_workbook

from assignments import services as assignment_services
from courses import content
from courses.models import Course, Enrolment
from courses.rules import STUDENT
from grading import services
from grading.export import export_gradebook
from grading.models import CategorisedItem, Grade, GradeCategory
from quizzes import services as quiz_services
from quizzes.models import Attempt

TRICK = '=HYPERLINK("https://evil.example","Click")'


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def add_assignment(teacher, course, section):
    def add(title, is_visible=True):
        return assignment_services.add_assignment(
            teacher, course.pk, section_id=section.pk, title=title, is_visible=is_visible,
            instructions="", due_at=timezone.now(), max_points=20, accepts_late=True,
        )

    return add


@pytest.fixture
def give(teacher):
    def give(assignment, user, points, released=True):
        now = timezone.now()
        return Grade.objects.create(
            assignment=assignment, enrolment=Enrolment.objects.get(user=user), points=points,
            feedback="Private words", grader=teacher, graded_at=now,
            released_at=now if released else None,
        )

    return give


@pytest.fixture
def full(teacher, student, course, section, add_assignment, give):
    """A released, an unreleased and a hidden grade, and a quiz."""
    give(add_assignment("Essay"), student, Decimal("17.5"))
    give(add_assignment("Report"), student, Decimal("8.25"), released=False)
    give(add_assignment("Old", is_visible=False), student, Decimal("3"))
    quiz = quiz_services.add_quiz(
        teacher, course.pk, section_id=section.pk, title="Quiz", is_visible=True,
        instructions="", due_at=timezone.now() + timedelta(days=1), max_attempts=1,
    )
    quiz_services.add_question(
        teacher, course.pk, quiz.item_id, type="short", text="?", points=4, options=[("A", True)]
    )
    Attempt.objects.create(
        quiz=quiz, enrolment=Enrolment.objects.get(user=student), points=3,
        submitted_at=timezone.now(),
    )
    return course


def read(actor, course):
    _, contents = export_gradebook(actor, course.pk)
    return load_workbook(BytesIO(contents))


def rows_of(sheet):
    return [list(row) for row in sheet.iter_rows(values_only=True)]


# Contents


def test_the_file_shows_the_gradebook(teacher, student, full):
    Enrolment.objects.create(user=make_user("Nora"), course=full, role=STUDENT)
    sheet = read(teacher, full)["Grades"]
    assert rows_of(sheet) == [
        [
            "Name", "Email", "Status", "Essay\nMaximum 20", "Report\nMaximum 20",
            "Old\nMaximum 20\nHidden from students", "Quiz\nMaximum 4", "Total",
        ],
        ["Nora", "nora@example.com", "Enrolled", None, None, None, None, None],
        # 17.5 + 3 of 24: neither the unreleased nor the hidden grade counts.
        ["Sam", "sam@example.com", "Enrolled", 17.5, 8.25, 3, 3, 0.854],
    ]
    assert sheet["H3"].number_format == "0.0%"


def test_unreleased_grades_are_marked(teacher, full):
    workbook = read(teacher, full)
    sheet = workbook["Grades"]
    assert sheet["E2"].number_format == '0.00" (not released)"' and sheet["E2"].data_type == "n"
    assert all("not released" not in sheet[cell].number_format for cell in ("D2", "F2", "G2"))
    notes = rows_of(workbook["Notes"])
    start = next(n for n, row in enumerate(notes) if row[0] == "Not released to students")
    assert notes[start + 1 :] == [
        ["Name", "Email", "Assignment", "Points"],
        ["Sam", "sam@example.com", "Report", 8.25],
    ]
    Grade.objects.update(released_at=timezone.now())
    assert ["Not released to students", "None", None, None][:2] in [
        row[:2] for row in rows_of(read(teacher, full)["Notes"])
    ]


def test_totals_are_those_of_the_gradebook(teacher, student, full):
    """Also with weights, and rounded in the same way."""
    exams = GradeCategory.objects.create(course=full, name="Exams", weight=70)
    homework = GradeCategory.objects.create(course=full, name="Homework", weight=30)
    items = {item.title: item for item in full.sections.get().items.all()}
    CategorisedItem.objects.create(item=items["Essay"], category=exams)
    CategorisedItem.objects.create(item=items["Quiz"], category=homework)
    [row] = services.get_gradebook(teacher, full.pk)["rows"]
    workbook = read(teacher, full)
    assert workbook["Grades"]["H2"].value == float(row["total"].percentage / 100) == 0.838
    assert workbook["Grades"]["D1"].value == "Essay\nMaximum 20\nExams"
    notes = dict(row[:2] for row in rows_of(workbook["Notes"]))
    assert notes["Weights"] == "Exams 70%, Homework 30%"
    assert notes["No grade category, so not in the total"] == "Report, Old"


def test_unenrolled_students_are_labelled(teacher, student, full):
    Enrolment.objects.filter(user=student).update(is_active=False)
    assert read(teacher, full)["Grades"]["C2"].value == "Unenrolled"


def test_texts_never_become_formulas(teacher, student, course, add_assignment, give):
    type(student).objects.filter(pk=student.pk).update(name=TRICK)
    Course.objects.update(title=TRICK, code="=1+1")
    give(add_assignment("@SUM(1)\x07"), student, Decimal(5), released=False)
    GradeCategory.objects.create(course=course, name="=1+2", weight=100)
    name, contents = export_gradebook(teacher, course.pk)
    workbook = load_workbook(BytesIO(contents))
    cells = [cell for sheet in workbook for row in sheet.iter_rows() for cell in row]
    assert TRICK in [cell.value for cell in cells]
    assert {cell.data_type for cell in cells} == {"s", "n"}
    texts = [cell for cell in cells if cell.data_type == "s"]
    assert all(cell.quotePrefix for cell in texts)
    with ZipFile(BytesIO(contents)) as archive:
        sheets = [archive.read(n) for n in archive.namelist() if "worksheets/" in n]
    assert len(sheets) == 2 and not any(b"<f>" in sheet for sheet in sheets)
    assert name.startswith("-1-1-grades-")


@pytest.mark.parametrize("character", ["\ufffe", "\uffff", "\x07"])
def test_no_name_can_break_the_file(as_user, teacher, student, full, character):
    as_user(student).post(url("profile"), {"name": f"Sam{character}my"})
    student.refresh_from_db()
    assert student.name == f"Sam{character}my" or character == "\x07"
    Course.objects.update(title=f"Programming{character}")
    workbook = read(teacher, full)
    assert workbook["Grades"]["A2"].value.startswith("Sam")
    assert character not in workbook["Grades"]["A2"].value
    assert workbook["Notes"]["B1"].value == "CS101 Programming"


def test_feedback_is_left_out(teacher, full):
    _, contents = export_gradebook(teacher, full.pk)
    with ZipFile(BytesIO(contents)) as archive:
        assert not any(b"Private words" in archive.read(name) for name in archive.namelist())


def test_an_empty_course_gives_a_file_without_students(as_user, teacher, course):
    assert rows_of(read(teacher, course)["Grades"]) == [["Name", "Email", "Status", "Total"]]
    page = as_user(teacher).get(url("course_grades", course.pk)).content.decode()
    assert "Download" not in page


def test_more_students_need_no_more_queries(teacher, full):
    def count():
        with CaptureQueriesContext(connection) as queries:
            export_gradebook(teacher, full.pk)
        return len(queries)

    few = count()
    for number in range(5):
        Enrolment.objects.create(user=make_user(f"S{number}"), course=full, role=STUDENT)
    assert count() == few


# The download


def test_downloading_from_the_gradebook(as_user, teacher, full, monkeypatch):
    now = datetime(2027, 1, 31, 22, 30, tzinfo=UTC)  # already February in Istanbul
    monkeypatch.setattr(timezone, "now", lambda: now)
    Course.objects.update(code="CS 1/ü")
    client, address = as_user(teacher), url("grades_export", full.pk)
    page = client.get(url("course_grades", full.pk)).content.decode()
    assert address in page and "Keep it safe" in page
    response = client.get(address)
    assert response["Content-Type"].endswith("spreadsheetml.sheet")
    assert response["Content-Disposition"].startswith("attachment")
    assert "CS-1-%C3%BC-grades-2027-02-01.xlsx" in response["Content-Disposition"]
    assert "no-store" in response["Cache-Control"]
    notes = dict(row[:2] for row in rows_of(load_workbook(BytesIO(response.content))["Notes"]))
    assert notes["Exported"].startswith("2027-02-01 01:30")
    assert client.post(address).status_code == 405


@pytest.mark.parametrize("archived", [False, True])
def test_admins_can_download_too(as_user, admin, full, archived):
    Course.objects.update(is_archived=archived)
    assert as_user(admin).get(url("grades_export", full.pk)).status_code == 200


@pytest.mark.parametrize("who, status", [("student", 403), ("outsider", 404)])
def test_others_cannot_download(who, status, request, as_user, full):
    user = request.getfixturevalue(who)
    client, address = as_user(user), url("grades_export", full.pk)
    assert client.get(address).status_code == status
    with pytest.raises((PermissionDenied, Http404)):
        export_gradebook(user, full.pk)
    assert address not in client.get(url("course_grades", full.pk)).content.decode()


def test_visitors_and_former_teachers_cannot_download(client, as_user, teacher, full):
    address = url("grades_export", full.pk)
    assert client.get(address).url.startswith(url("login"))
    Enrolment.objects.filter(user=teacher).update(is_active=False)
    assert as_user(teacher).get(address).status_code == 404
