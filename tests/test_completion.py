"""UC-18 acceptance criteria, including denied access."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from helpers import make_user, url

from assignments import services as assignment_services
from audit.models import Entry
from completion import services
from completion.models import Tick
from completion.rules import check_can_tick, count_progress
from courses import content
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rules import STUDENT, TEACHER
from grading import services as grading_services
from quizzes import services as quiz_services


@pytest.fixture
def items(teacher, course):
    """The IDs of a page, link, assignment and quiz, by title."""
    section = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    items = {
        title: content.add_item(
            teacher, course.pk, section.pk, type=type, title=title, is_visible=True,
            content=value,
        ).pk
        for title, type, value in (
            ("Reading", "page", "Text"), ("Site", "link", "https://example.com")
        )
    }
    general = {
        "section_id": section.pk, "is_visible": True, "instructions": "",
        "due_at": timezone.now() + timedelta(days=1),
    }
    items["Essay"] = assignment_services.add_assignment(
        teacher, course.pk, title="Essay", max_points=20, accepts_late=True, **general
    ).item_id
    items["Quiz"] = quiz_services.add_quiz(
        teacher, course.pk, title="Quiz", max_attempts=2, **general
    ).item_id
    quiz_services.add_question(
        teacher, course.pk, items["Quiz"], type="short", text="?", points=1,
        options=[("Yes", True)],
    )
    return items


def tick(user, course, item_id, is_done=True):
    services.set_done(user, course.pk, item_id, is_done=is_done)


def take_quiz(student, course, item_id):
    form = quiz_services.get_quiz_form(student, course.pk, item_id)
    quiz_services.hand_in(
        student, course.pk, item_id, answers={}, seen_version=form.version,
        seen_used=form.used, blank_warned=True,
    )


def progress(student, course):
    """The text, which must be the same in all three places."""
    own = str(services.get_own_progress(student, course.pk))
    assert str(services.get_dashboard_progress(student)[course.pk]) == own
    teacher = Enrolment.objects.get(course=course, role=TEACHER).user
    rows = services.get_progress_table(teacher, course.pk)["rows"]
    assert [str(r["progress"]) for r in rows if r["enrolment"].user == student] == [own]
    return own


def page_of(client, name, *args):
    return client.get(url(name, *args)).content.decode()


# Rules, without a database


def test_progress_rule():
    assert str(count_progress([True, False, True])) == "2 of 3 done"
    assert count_progress([]).total == 0


def test_only_content_is_marked_by_hand():
    for type in ("page", "file", "link", "video"):
        check_can_tick(type)
    for type in ("assignment", "quiz"):
        with pytest.raises(ValidationError):
            check_can_tick(type)


# What students do and see


def test_student_marks_and_undoes(as_user, student, course, items):
    client = as_user(student)
    page = page_of(client, "course_detail", course.pk)
    assert "0 of 4 done" in page and "Your teachers can see" in page
    assert page.count("Mark as done") == 2  # not the assignment and quiz
    for _ in range(2):  # a double click
        response = client.post(url("item_done", course.pk, items["Reading"]))
        assert response.url == url("course_detail", course.pk) + f"#item-{items['Reading']}"
    assert Tick.objects.count() == 1 and progress(student, course) == "1 of 4 done"
    page = page_of(client, "course_detail", course.pk)
    assert "1 of 4 done" in page and "Mark as not done" in page
    assert "1 of 4 done" in page_of(client, "dashboard")
    for _ in range(2):
        client.post(url("item_not_done", course.pk, items["Reading"]))
    assert progress(student, course) == "0 of 4 done"
    assert not Entry.objects.exists()


def test_marking_on_the_page_of_the_item(as_user, student, course, items):
    client = as_user(student)
    address = url("item_detail", course.pk, items["Reading"])
    assert "Mark as done" in client.get(address).content.decode()
    data = {"on_item_page": "1"}
    assert client.post(url("item_done", course.pk, items["Reading"]), data).url == address
    assert "Mark as not done" in client.get(address).content.decode()


def test_opening_the_address_changes_nothing(as_user, student, course, items):
    as_user(student).get(url("item_done", course.pk, items["Reading"]))
    assert not Tick.objects.exists()


def test_work_is_done_when_handed_in(student, course, items):
    assignment_services.submit(student, course.pk, items["Essay"], text="Done")
    assert progress(student, course) == "1 of 4 done"
    for _ in range(2):
        take_quiz(student, course, items["Quiz"])
    assert progress(student, course) == "2 of 4 done"
    for title in ("Essay", "Quiz"):
        for is_done in (True, False):
            with pytest.raises(ValidationError):
                tick(student, course, items[title], is_done)
    assert not Tick.objects.exists() and progress(student, course) == "2 of 4 done"


def test_a_grade_without_work_is_not_done(teacher, student, course, items):
    enrolment = Enrolment.objects.get(user=student)
    grading_services.save_grade(
        teacher, course.pk, items["Essay"], enrolment.pk, points=Decimal(0), feedback="",
        seen_version="",
    )
    assert progress(student, course) == "0 of 4 done"


@pytest.mark.parametrize("model", [CourseItem, Section])
def test_hidden_items_do_not_count(as_user, teacher, student, course, items, model):
    tick(student, course, items["Reading"])
    section = Section.objects.get()
    other = content.add_section(teacher, course.pk, title="Week 2", is_visible=True)
    content.add_item(
        teacher, course.pk, other.pk, type="page", title="More", is_visible=True, content="x"
    )
    assert progress(student, course) == "1 of 5 done"
    hidden = {CourseItem: items["Reading"], Section: section.pk}[model]
    model.objects.filter(pk=hidden).update(is_visible=False)
    left = 4 if model is CourseItem else 1
    assert progress(student, course) == f"0 of {left} done"
    assert "Reading" not in page_of(as_user(teacher), "course_progress", course.pk)
    with pytest.raises(Http404):
        tick(student, course, items["Reading"])
    model.objects.filter(pk=hidden).update(is_visible=True)
    assert progress(student, course) == "1 of 5 done"  # the mark was kept


def test_archived_course_keeps_its_progress(as_user, student, course, items):
    tick(student, course, items["Reading"])
    Course.objects.update(is_archived=True)
    assert progress(student, course) == "1 of 4 done"
    client = as_user(student)
    for name in ("item_done", "item_not_done"):
        page = client.post(url(name, course.pk, items["Reading"]), follow=True)
        assert "This course is archived, so it cannot be changed." in page.content.decode()
    page = page_of(client, "course_detail", course.pk)
    assert "1 of 4 done" in page and "Mark as" not in page
    assert "Mark as" not in page_of(client, "item_detail", course.pk, items["Reading"])
    assert Tick.objects.count() == 1


def test_course_without_items_shows_no_progress(as_user, student, course):
    client = as_user(student)
    assert "Your progress" not in page_of(client, "course_detail", course.pk)
    assert "0 of 0" not in page_of(client, "dashboard")


def test_deleting_an_item_deletes_its_marks(teacher, student, course, items):
    tick(student, course, items["Reading"])
    content.delete_item(teacher, course.pk, items["Reading"])
    assert not Tick.objects.exists() and progress(student, course) == "0 of 3 done"


# What teachers see


def test_teacher_sees_everyone(as_user, teacher, admin, student, course, items):
    nora = make_user("Nora")
    Enrolment.objects.create(user=nora, course=course, role=STUDENT)
    tick(student, course, items["Reading"])
    take_quiz(nora, course, items["Quiz"])
    table = services.get_progress_table(teacher, course.pk)
    assert [item.title for item in table["items"]] == ["Reading", "Site", "Essay", "Quiz"]
    assert [(row["enrolment"].user, row["cells"]) for row in table["rows"]] == [
        (nora, [False, False, False, True]), (student, [True, False, False, False]),
    ]
    for user in (teacher, admin):
        client = as_user(user)
        assert page_of(client, "course_progress", course.pk).count("1 of 4 done") == 2
        page = page_of(client, "course_detail", course.pk)
        assert "Student progress" in page
        assert "Your progress" not in page and "Mark as" not in page
        assert "of 4 done" not in page_of(client, "dashboard")


def test_unenrolled_students_are_left_out_until_they_return(teacher, student, course, items):
    tick(student, course, items["Reading"])
    enrolments = Enrolment.objects.filter(user=student)
    enrolments.update(is_active=False)
    assert services.get_progress_table(teacher, course.pk)["rows"] == []
    assert services.get_dashboard_progress(student) == {}
    enrolments.update(is_active=True)
    assert progress(student, course) == "1 of 4 done"


# Denied access


def test_students_see_only_their_own_progress(as_user, student, course, items):
    nora = make_user("Nora")
    Enrolment.objects.create(user=nora, course=course, role=STUDENT)
    tick(nora, course, items["Reading"])
    take_quiz(nora, course, items["Quiz"])
    assert progress(student, course) == "0 of 4 done"
    client = as_user(student)
    assert client.get(url("course_progress", course.pk)).status_code == 403
    assert "Student progress" not in page_of(client, "course_detail", course.pk)
    tick(student, course, items["Reading"], is_done=False)
    assert progress(nora, course) == "2 of 4 done"


def test_only_students_mark_items(as_user, client, teacher, admin, outsider, course, items):
    address = url("item_done", course.pk, items["Reading"])
    assert client.post(address).url.startswith(url("login"))
    assert client.get(url("course_progress", course.pk)).url.startswith(url("login"))
    for user, error, status in (
        (teacher, PermissionDenied, 403), (admin, PermissionDenied, 403), (outsider, Http404, 404)
    ):
        with pytest.raises(error):
            tick(user, course, items["Reading"])
        assert as_user(user).post(address).status_code == status
    assert as_user(outsider).get(url("course_progress", course.pk)).status_code == 404
    assert not Tick.objects.exists()


@pytest.mark.parametrize("change", [{"is_active": False}, {"course_hidden": True}])
def test_students_without_access_cannot_mark(as_user, student, course, items, change):
    if "course_hidden" in change:
        Course.objects.update(is_visible=False)
    else:
        Enrolment.objects.filter(user=student).update(**change)
    response = as_user(student).post(url("item_done", course.pk, items["Reading"]))
    assert response.status_code == 404 and not Tick.objects.exists()
    assert services.get_dashboard_progress(student) == {}


def test_items_of_another_course_cannot_be_used(student, category, course, items):
    other = Course.objects.create(category=category, code="X9", title="Other", is_visible=True)
    Enrolment.objects.create(user=student, course=other, role=STUDENT)
    with pytest.raises(Http404):
        tick(student, other, items["Reading"])
    tick(student, course, items["Reading"])
    assert services.get_own_progress(student, other.pk).total == 0
    assert set(services.get_dashboard_progress(student)) == {course.pk}


def test_teacher_of_another_course_sees_nothing(as_user, category, course, items):
    tom = make_user("Tom")
    other = Course.objects.create(category=category, code="X9", title="Other", is_visible=True)
    Enrolment.objects.create(user=tom, course=other, role=TEACHER)
    assert as_user(tom).get(url("course_progress", course.pk)).status_code == 404


def test_number_of_queries_does_not_grow(client, teacher, student, course, items):
    def count(user, name, *args):
        client.force_login(user)
        with CaptureQueriesContext(connection) as queries:
            assert client.get(url(name, *args)).status_code == 200
        return len(queries)

    pages = [
        (student, "course_detail", course.pk), (student, "dashboard"),
        (teacher, "course_progress", course.pk),
    ]
    before = [count(*page) for page in pages]
    section = Section.objects.get()
    for number in range(5):
        added = content.add_item(
            teacher, course.pk, section.pk, type="page", title=f"Page {number}",
            is_visible=True, content="x",
        )
        tick(student, course, added.pk)
        Enrolment.objects.create(user=make_user(f"S{number}"), course=course, role=STUDENT)
    assert [count(*page) for page in pages] == before
