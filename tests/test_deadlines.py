"""UC-16 acceptance criteria, including denied access."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from helpers import make_user, url

from assignments import services as assignment_services
from courses import content
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rules import STUDENT, TEACHER
from deadlines import services, views
from deadlines.rules import get_assignment_status, get_quiz_status, is_overdue
from grading import services as grading_services
from quizzes import services as quiz_services
from quizzes.models import Quiz

NOW = timezone.now()
DAY = timedelta(days=1)


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def add_assignment(teacher, course, section):
    def add(title, due_at=NOW + DAY, *, accepts_late=False):
        return assignment_services.add_assignment(
            teacher, course.pk, section_id=section.pk, title=title, is_visible=True,
            instructions="", due_at=due_at, max_points=20, accepts_late=accepts_late,
        ).item_id

    return add


@pytest.fixture
def add_quiz(teacher, course, section):
    def add(title, due_at=NOW + DAY, *, questions=1):
        item_id = quiz_services.add_quiz(
            teacher, course.pk, section_id=section.pk, title=title, is_visible=True,
            instructions="", due_at=due_at, max_attempts=2,
        ).item_id
        for _ in range(questions):
            quiz_services.add_question(
                teacher, course.pk, item_id, type="short", text="?", points=1,
                options=[("Yes", True)],
            )
        return item_id

    return add


def titles(deadlines):
    return [deadline.item.title for deadline in deadlines]


def statuses(deadlines):
    return {d.item.title: d.status.label if d.status else None for d in deadlines}


def dashboard(user):
    return titles(services.get_dashboard_deadlines(user)["soon"])


def grade(teacher, student, course, item_id):
    enrolment = Enrolment.objects.get(user=student, course=course)
    ids = course.pk, item_id, enrolment.pk
    grading_services.save_grade(
        teacher, *ids, points=Decimal("13.37"), feedback="",
        seen_version=grading_services.get_student_work(teacher, *ids).version,
    )


# Rules, without a database


@pytest.mark.parametrize(
    "is_submitted, is_graded, label, needs_work",
    [
        (False, False, "Not submitted", True),
        (True, False, "Submitted", False),
        (True, True, "Graded", False),
        (False, True, "Graded", False),
    ],
)
def test_assignment_status(is_submitted, is_graded, label, needs_work):
    status = get_assignment_status(is_submitted=is_submitted, is_graded=is_graded)
    assert (status.label, status.needs_work) == (label, needs_work)


@pytest.mark.parametrize(
    "is_taken, has_questions, label, needs_work",
    [
        (False, True, "Not taken", True),
        (True, True, "Taken", False),
        (False, False, "No questions yet", False),
    ],
)
def test_quiz_status(is_taken, has_questions, label, needs_work):
    status = get_quiz_status(is_taken=is_taken, has_questions=has_questions)
    assert (status.label, status.needs_work) == (label, needs_work)


def test_overdue_rule():
    todo = get_assignment_status(is_submitted=False, is_graded=False)
    done = get_assignment_status(is_submitted=True, is_graded=False)

    def check(now=NOW + DAY, accepts_late=True, status=todo):
        return is_overdue(now=now, due_at=NOW, accepts_late=accepts_late, status=status)

    assert check()
    assert not check(now=NOW)  # exactly on the due date
    assert not check(accepts_late=False)
    assert not check(status=done)
    assert not check(status=None)  # a teacher


# What students see


def test_status_follows_the_work(as_user, teacher, student, course, add_assignment, add_quiz):
    essay, lab = add_assignment("Essay"), add_assignment("Lab")
    quiz = add_quiz("Quiz")
    add_quiz("Empty", questions=0)
    assert statuses(services.list_upcoming(student)[1]) == {
        "Essay": "Not submitted", "Lab": "Not submitted", "Quiz": "Not taken",
        "Empty": "No questions yet",
    }
    assert dashboard(student) == ["Essay", "Lab", "Quiz"]
    assignment_services.submit(student, course.pk, essay, text="Done")
    grade(teacher, student, course, lab)
    form = quiz_services.get_quiz_form(student, course.pk, quiz)
    quiz_services.hand_in(
        student, course.pk, quiz, answers={}, seen_version=form.version, seen_used=0,
        blank_warned=True,
    )
    assert statuses(services.list_upcoming(student)[1]) == {
        "Essay": "Submitted", "Lab": "Graded", "Quiz": "Taken", "Empty": "No questions yet",
    }
    assert dashboard(student) == []
    client = as_user(student)
    page = client.get(url("deadlines")).content.decode()
    assert "Graded" in page and "13.37" not in page  # not released
    assert url("quiz_detail", course.pk, quiz) in page
    assert url("assignment_detail", course.pk, essay) in page
    assert "Nothing needs your attention" in client.get(url("dashboard")).content.decode()


def test_status_is_the_students_own(student, course, add_assignment):
    essay = add_assignment("Essay")
    classmate = make_user("Nora")
    Enrolment.objects.create(user=classmate, course=course, role=STUDENT)
    assignment_services.submit(classmate, course.pk, essay, text="Done")
    assert statuses(services.list_upcoming(student)[1]) == {"Essay": "Not submitted"}
    assert statuses(services.list_upcoming(classmate)[1]) == {"Essay": "Submitted"}


def test_order_and_days(as_user, student, add_assignment, add_quiz):
    # Istanbul is 3 hours ahead of UTC, so these are on two days there.
    zone = timezone.get_default_timezone()
    add_quiz("Next day", datetime(2090, 6, 2, 0, 30, tzinfo=zone))
    add_assignment("Evening", datetime(2090, 6, 1, 23, 30, tzinfo=zone))
    add_assignment("Morning", datetime(2090, 6, 1, 9, 0, tzinfo=zone))
    assert titles(services.list_upcoming(student)[1]) == ["Morning", "Evening", "Next day"]
    page = as_user(student).get(url("deadlines")).content.decode()
    places = [
        page.index(text)
        for text in ("1 June 2090", "Morning", "Evening", "2 June 2090", "Next day")
    ]
    assert places == sorted(places) and page.count("1 June 2090") == 1


def test_overdue_and_past(as_user, student, course, add_assignment, add_quiz):
    late = add_assignment("Late", NOW - DAY, accepts_late=True)
    add_assignment("Closed", NOW - 2 * DAY)
    add_quiz("Old quiz", NOW - 3 * DAY)
    overdue, upcoming = services.list_upcoming(student)
    assert titles(overdue) == ["Late"] and upcoming == []
    assert titles(services.list_past(student)) == ["Late", "Closed", "Old quiz"]
    client = as_user(student)
    assert "Overdue" in client.get(url("deadlines")).content.decode()
    page = client.get(url("dashboard")).content.decode()
    assert "You have 1 overdue assignment that" in page and "Late" not in page
    assert "Nothing else is due" in page and "Nothing needs your attention" not in page
    assignment_services.submit(student, course.pk, late, text="Done", late_warned=True)
    assert services.list_upcoming(student) == ([], [])
    assert statuses(services.list_past(student))["Late"] == "Submitted"


def test_changed_due_date_shows_at_once(student, add_quiz):
    add_quiz("Quiz", NOW - DAY)
    assert services.list_upcoming(student) == ([], [])
    Quiz.objects.update(due_at=NOW + DAY)
    assert titles(services.list_upcoming(student)[1]) == ["Quiz"]


def test_dashboard_shows_the_next_five_within_two_weeks(student, add_assignment):
    add_assignment("Far", NOW + 15 * DAY)
    for number in range(6, 0, -1):
        add_assignment(f"Work {number}", NOW + number * DAY)
    assert dashboard(student) == [f"Work {number}" for number in range(1, 6)]
    assert "Far" in titles(services.list_upcoming(student)[1])


def test_past_deadlines_have_pages(as_user, monkeypatch, student, add_assignment):
    monkeypatch.setattr(views, "DEADLINES_PER_PAGE", 1)
    add_assignment("Older", NOW - 2 * DAY)
    add_assignment("Newer", NOW - DAY)
    client = as_user(student)
    page = client.get(url("past_deadlines")).content.decode()
    assert "Newer" in page and "Older" not in page and "Page 1 of 2" in page
    assert "Older" in client.get(url("past_deadlines") + "?page=2").content.decode()


# What teachers see


def test_teachers_see_deadlines_without_a_status(as_user, teacher, course, add_assignment):
    hidden = add_assignment("Hidden")
    add_assignment("Late", NOW - DAY, accepts_late=True)
    CourseItem.objects.filter(pk=hidden).update(is_visible=False)
    overdue, upcoming = services.list_upcoming(teacher)
    assert overdue == [] and statuses(upcoming) == {"Hidden": None}
    page = as_user(teacher).get(url("deadlines")).content.decode()
    assert "Hidden from students" in page and "Not submitted" not in page
    assert dashboard(teacher) == ["Hidden"]


def test_teacher_in_one_course_and_student_in_another(
    student, category, teacher, course, add_assignment
):
    add_assignment("Taking")
    other = Course.objects.create(category=category, code="X9", title="Other", is_visible=True)
    Enrolment.objects.create(user=student, course=other, role=TEACHER)
    section = content.add_section(student, other.pk, title="Week 1", is_visible=True)
    assignment_services.add_assignment(
        student, other.pk, section_id=section.pk, title="Teaching", is_visible=False,
        instructions="", due_at=NOW + DAY, max_points=1, accepts_late=False,
    )
    assert statuses(services.list_upcoming(student)[1]) == {
        "Taking": "Not submitted", "Teaching": None,
    }


# Denied access


@pytest.mark.parametrize("hidden", ["item", "section", "course", "archived", "unenrolled"])
def test_students_see_only_what_they_can_open(
    as_user, student, add_assignment, add_quiz, hidden
):
    add_assignment("Essay")
    add_quiz("Quiz")
    add_assignment("Old essay", NOW - DAY, accepts_late=True)
    if hidden == "archived":
        Course.objects.update(is_archived=True)
    elif hidden == "unenrolled":
        Enrolment.objects.filter(user=student).update(is_active=False)
    else:
        model = {"item": CourseItem, "section": Section, "course": Course}[hidden]
        model.objects.update(is_visible=False)
    assert services.list_upcoming(student) == ([], []) and services.list_past(student) == []
    client = as_user(student)
    for name in ("deadlines", "past_deadlines", "dashboard"):
        page = client.get(url(name)).content.decode()
        assert "ssay" not in page and "Quiz" not in page


def test_people_outside_the_course_see_nothing(as_user, client, admin, outsider, add_quiz):
    add_quiz("Quiz")
    for name in ("deadlines", "past_deadlines"):
        assert client.get(url(name)).url.startswith(url("login"))
    for user in (admin, outsider):
        assert services.list_upcoming(user) == ([], [])
        page = as_user(user).get(url("dashboard")).content.decode()
        assert "All deadlines" not in page


def test_number_of_queries_does_not_grow(
    as_user, student, add_assignment, add_quiz, django_assert_max_num_queries
):
    for number in range(8):
        add_assignment(f"Work {number}")
        add_quiz(f"Quiz {number}")
    client = as_user(student)
    with django_assert_max_num_queries(8):
        client.get(url("deadlines"))
