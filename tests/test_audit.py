"""UC-13 acceptance criteria, including denied access."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone
from helpers import make_user, url

from assignments import services as assignment_services
from audit import services as audit
from audit.models import Action, Entry
from courses import content, services
from courses import log_views
from courses.models import Category, Course, Enrolment
from courses.rules import STUDENT, TEACHER
from grading import services as grading_services
from grading.models import Grade
from identity import services as identity_services
from quizzes import services as quiz_services

NOW = timezone.now()


def get_entries(*fields):
    """What was logged, oldest first."""
    fields = fields or ("action", "actor_name", "subject_name", "old", "new", "details")
    return list(Entry.objects.order_by("pk").values_list(*fields))


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def work_ids(teacher, student, course, section):
    assignment = assignment_services.add_assignment(
        teacher, course.pk, section_id=section.pk, title="Essay", is_visible=True,
        instructions="", due_at=NOW + timedelta(days=1), max_points=20, accepts_late=True,
    )
    return course.pk, assignment.item_id, Enrolment.objects.get(user=student).pk


def give(teacher, work_ids, points="15.5", feedback="Private words"):
    return grading_services.save_grade(
        teacher, *work_ids, points=Decimal(points), feedback=feedback, seen_version=""
    )


# What is logged


def test_grades(teacher, course, work_ids):
    give(teacher, work_ids)
    give(teacher, work_ids)  # nothing changed
    give(teacher, work_ids, points="12")
    grading_services.release_grades(teacher, *work_ids[:2])
    grading_services.release_grades(teacher, *work_ids[:2])  # nothing left
    give(teacher, work_ids, points="12", feedback="Other private words")
    grading_services.remove_grade(teacher, *work_ids)
    assert get_entries() == [
        ("grade-given", "Tess", "Sam", "", "15.50 of 20", ""),
        ("grade-changed", "Tess", "Sam", "15.50 of 20", "12.00 of 20", ""),
        ("grade-released", "Tess", "Sam", "", "12.00 of 20", ""),
        ("grade-changed", "Tess", "Sam", "12.00 of 20", "12.00 of 20",
         "Feedback changed, Already released"),
        ("grade-removed", "Tess", "Sam", "12.00 of 20", "", "Already released"),
    ]
    assert set(get_entries("course_id", "course_name", "item_name")) == {
        (course.pk, "CS101 Programming", "Essay")
    }
    assert not Entry.objects.filter(details__icontains="private").exists()


def test_release_has_an_entry_for_each_student(teacher, course, work_ids):
    give(teacher, work_ids)
    nora = Enrolment.objects.create(user=make_user("Nora"), course=course, role=STUDENT)
    give(teacher, (*work_ids[:2], nora.pk), points="3")
    assert grading_services.release_grades(teacher, *work_ids[:2]) == 2
    released = Entry.objects.filter(action=Action.GRADE_RELEASED)
    assert set(released.values_list("subject_name", "new")) == {
        ("Sam", "15.50 of 20"), ("Nora", "3.00 of 20"),
    }


def test_enrolments_and_roles(admin, teacher, course):
    make_user("Nora")
    pk = services.enrol(teacher, course.pk, email="nora@example.com", role=STUDENT).pk
    services.unenrol(teacher, course.pk, pk)
    services.enrol(admin, course.pk, email="nora@example.com", role=TEACHER)
    services.change_role(admin, course.pk, pk, role=TEACHER)  # nothing changed
    services.change_role(admin, course.pk, pk, role=STUDENT)
    assert get_entries() == [
        ("enrolled", "Tess", "Nora", "", "Student", ""),
        ("unenrolled", "Tess", "Nora", "Student", "", ""),
        ("enrolled-again", "Admin", "Nora", "Student", "Teacher", ""),
        ("role-changed", "Admin", "Nora", "Teacher", "Student", ""),
    ]


def test_accounts(admin):
    def save(user, **changes):
        data = {"name": user.name, "email": user.email, "is_admin": user.is_admin, **changes}
        identity_services.update_user(admin, user.pk, build_absolute_uri=str, **data)
        user.refresh_from_db()

    for name, is_admin in (("Nora", False), ("Ann", True)):
        identity_services.create_user(
            admin, name=name, email=f"{name}@example.com", is_admin=is_admin,
            build_absolute_uri=str,
        )
    nora = type(admin).objects.get(name="Nora")
    save(nora, name="Nora B", email="other@example.com")  # not logged
    save(nora, is_admin=True)
    save(nora, is_admin=False)
    for is_active in (False, False, True, True):
        identity_services.set_user_active(admin, nora.pk, is_active=is_active)
    assert get_entries("action", "subject_name", "details") == [
        ("admin-given", "Ann", "New account"),
        ("admin-given", "Nora B", ""),
        ("admin-removed", "Nora B", ""),
        ("suspended", "Nora B", ""),
        ("reactivated", "Nora B", ""),
    ]


def test_quiz_corrections(teacher, student, course, section):
    quiz = quiz_services.add_quiz(
        teacher, course.pk, section_id=section.pk, title="Capitals", is_visible=True,
        instructions="", due_at=NOW + timedelta(days=1), max_attempts=1,
    )
    ids = course.pk, quiz.item_id
    question = quiz_services.add_question(
        teacher, *ids, type="short", text="Peru?", points=1, options=[("Lima", True)]
    )

    def correct(text, *answers):
        quiz_services.update_question(
            teacher, *ids, question.pk, text=text, points=1,
            options=[(answer, True) for answer in answers],
        )

    correct("Capital of Peru?", "Lima")  # nobody has taken it yet
    form = quiz_services.get_quiz_form(student, *ids)
    quiz_services.hand_in(
        student, *ids, answers={question.pk: "Cusco"}, seen_version=form.version, seen_used=0
    )
    correct("Capital of Peru?", "Lima")  # nothing changed
    correct("Capital of Peru?", "Lima", "Cusco")
    correct("Peru?", "Lima", "Cusco")
    assert get_entries("item_name", "old", "new", "details") == [
        ("Capitals", "“Lima”", "“Lima”, “Cusco”", "Question 1, answers changed, 1 attempt scored again"),
        ("Capitals", "", "", "Question 1, wording changed, 1 attempt scored again"),
    ]


@pytest.mark.parametrize(
    "type, before, after, old, new",
    [
        ("choice", [("A", True), ("B", False)], [("B", False), ("A", True)],
         "option 1: “A”", "option 2: “A”"),
        ("short", [("1, 2", True)], [("1", True), ("2", True)], "“1, 2”", "“1”, “2”"),
    ],
)
def test_corrections_that_look_alike(
    teacher, student, course, section, type, before, after, old, new
):
    quiz = quiz_services.add_quiz(
        teacher, course.pk, section_id=section.pk, title="Quiz", is_visible=True,
        instructions="", due_at=NOW + timedelta(days=1), max_attempts=1,
    )
    ids = course.pk, quiz.item_id
    question = quiz_services.add_question(
        teacher, *ids, type=type, text="?", points=1, options=before
    )
    form = quiz_services.get_quiz_form(student, *ids)
    quiz_services.hand_in(
        student, *ids, answers={}, seen_version=form.version, seen_used=0, blank_warned=True
    )
    quiz_services.update_question(
        teacher, *ids, question.pk, text="?", points=1, options=after
    )
    [entry] = get_entries("old", "new", "details")
    assert entry[:2] == (old, new) and "answers changed" in entry[2]


def test_maximum_of_graded_work(as_user, teacher, course, section, work_ids):
    def save(maximum):
        assignment_services.update_assignment(
            teacher, *work_ids[:2], section_id=section.pk, title="Essay", is_visible=True,
            instructions="", due_at=NOW, max_points=maximum, accepts_late=True,
        )

    save(30)  # no grades yet
    give(teacher, work_ids)
    save(30)  # nothing changed
    save(100)
    with pytest.raises(ValidationError):
        save(10)  # below the points given
    assert get_entries("action", "item_name", "old", "new", "details") == [
        ("grade-given", "Essay", "", "15.50 of 30", ""),
        ("max-points-changed", "Essay", "30", "100", "1 grade affected"),
    ]
    page = as_user(teacher).get(url("course_log", course.pk) + "?action=max-points-changed")
    assert "1 grade affected" in page.content.decode()


def test_refused_changes_are_not_logged(admin, teacher, student, course, work_ids):
    give(teacher, work_ids)
    Entry.objects.all()._raw_delete("default")
    sam = work_ids[2]
    refused = [
        lambda: give(teacher, work_ids, points="21"),
        lambda: give(student, work_ids),
        lambda: grading_services.release_grades(student, *work_ids[:2]),
        lambda: grading_services.remove_grade(student, *work_ids),
        lambda: services.enrol(teacher, course.pk, email="sam@example.com", role=STUDENT),
        lambda: services.unenrol(student, course.pk, sam),
        lambda: services.change_role(teacher, course.pk, sam, role=TEACHER),
        lambda: services.change_role(admin, course.pk, sam, role=TEACHER),  # has a grade
        lambda: identity_services.set_user_active(teacher, student.pk, is_active=False),
        lambda: identity_services.set_user_active(admin, admin.pk, is_active=False),
    ]
    for change in refused:
        with pytest.raises((ValidationError, PermissionDenied)):
            change()
    assert not Entry.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_change_and_entry_are_saved_together(monkeypatch, teacher, course, work_ids):
    def fail(entries):
        raise OSError("The log cannot be written.")

    with pytest.raises(RuntimeError):  # outside a transaction
        audit.record(teacher, Action.ENROLLED)
    monkeypatch.setattr(audit, "record_all", fail)
    with pytest.raises(OSError):
        give(teacher, work_ids)
    with pytest.raises(OSError):
        services.unenrol(teacher, course.pk, work_ids[2])
    assert not Grade.objects.exists() and Enrolment.objects.get(pk=work_ids[2]).is_active


# Entries stay as they are


def test_entries_cannot_be_changed(teacher, work_ids):
    give(teacher, work_ids)
    entry = Entry.objects.get()
    with pytest.raises(TypeError):
        entry.save()
    with pytest.raises(TypeError):
        entry.delete()


def test_names_stay_as_they_were(as_user, admin, teacher, student, course, work_ids):
    give(teacher, work_ids)
    student.name = "Samuel"
    student.save()
    Course.objects.update(title="Coding")
    page = as_user(admin).get(url("full_log")).content.decode()
    assert "Sam<" in page and "Samuel" not in page and "CS101 Programming" in page


def test_a_borrowed_name_does_not_hide_who_it_was(
    as_user, admin, teacher, course, work_ids
):
    teacher.name = "Admin"
    teacher.save()
    give(teacher, work_ids)
    for user, name, args in ((admin, "full_log", []), (teacher, "course_log", [course.pk])):
        page = as_user(user).get(url(name, *args)).content.decode()
        assert "tess@example.com" in page and "sam@example.com" in page


def test_teachers_do_not_see_addresses_from_outside_the_course(
    as_user, admin, teacher, course
):
    make_user("Nora")
    enrolment = services.enrol(admin, course.pk, email="nora@example.com", role=STUDENT)
    services.unenrol(teacher, course.pk, enrolment.pk)
    page = url("course_log", course.pk)
    shown = as_user(teacher).get(page).content.decode()
    assert "Administrator" in shown and "admin@example.com" not in shown
    assert "nora@example.com" in shown  # also after unenrolment
    assert "admin@example.com" in as_user(admin).get(page).content.decode()
    type(admin).objects.filter(pk=admin.pk).update(is_admin=False)
    shown = as_user(teacher).get(page).content.decode()
    assert "Former administrator" in shown and "admin@example.com" not in shown


# The pages


@pytest.fixture
def two_courses(admin, teacher, course):
    """Entries in the teacher's course, in another one and outside any."""
    other = Course.objects.create(category=Category.objects.get(), code="X9", title="Other")
    for name, in_course in (("Nora", course), ("Olaf", other)):
        make_user(name)
        services.enrol(admin, in_course.pk, email=f"{name}@example.com", role=STUDENT)
    identity_services.set_user_active(admin, make_user("Zed").pk, is_active=False)
    return course, other


@pytest.mark.parametrize(
    "query, names",
    [
        ("", {"Nora", "Olaf", "Zed"}),
        ("?course=x9", {"Olaf"}),
        ("?person=nor", {"Nora"}),
        ("?person=ZED@example", {"Zed"}),
        ("?person=admin", {"Nora", "Olaf", "Zed"}),  # did it all
        ("?action=enrolled", {"Nora", "Olaf"}),
        ("?action=enrolled&course=cs101&person=o", {"Nora"}),
        ("?action=unknown", set()),
        ("?person=%00", set()),
    ],
)
def test_admin_filters_the_whole_log(as_user, admin, two_courses, query, names):
    response = as_user(admin).get(url("full_log") + query)
    assert response.status_code == 200
    assert {entry.subject_name for entry in response.context["page"]} == names


def test_teacher_sees_only_the_own_course(as_user, teacher, two_courses):
    course, other = two_courses
    client = as_user(teacher)
    assert url("course_log", course.pk) in client.get(
        url("course_detail", course.pk)
    ).content.decode()
    for query in ("", "?course=x9", "?person=nora"):
        page = client.get(url("course_log", course.pk) + query).content.decode()
        assert "Nora" in page and "Olaf" not in page and "Zed" not in page
    # Email addresses are not searched, so nothing can be learned about them.
    response = client.get(url("course_log", course.pk) + "?person=admin@example.com")
    assert not response.context["page"].object_list
    Course.objects.update(is_archived=True)
    assert "Nora" in client.get(url("course_log", course.pk)).content.decode()


def test_newest_first_with_pages_that_keep_the_filter(as_user, admin, two_courses, monkeypatch):
    monkeypatch.setattr(log_views, "ENTRIES_PER_PAGE", 1)
    client = as_user(admin)
    page = client.get(url("full_log") + "?action=enrolled").content.decode()
    assert "Olaf" in page and "Nora" not in page and "Page 1 of 2" in page
    assert "?action=enrolled&amp;page=2" in page
    page = client.get(url("full_log") + "?action=enrolled&page=2").content.decode()
    assert "Nora" in page and "Olaf" not in page


# Denied access


def test_who_may_open_the_log(as_user, client, admin, teacher, student, outsider, two_courses):
    course, other = two_courses
    full, own, others = (
        url("full_log"), url("course_log", course.pk), url("course_log", other.pk)
    )
    for page in (full, own):
        assert client.get(page).url.startswith(url("login"))
    expected = {
        admin: (200, 200, 200),
        teacher: (403, 200, 404),
        student: (403, 403, 404),
        outsider: (403, 404, 404),
    }
    for user, statuses in expected.items():
        client = as_user(user)
        assert tuple(client.get(page).status_code for page in (full, own, others)) == statuses
        assert client.post(own).status_code == 405
        # A mistake in the filter must not skip the check.
        invalid = tuple(
            client.get(f"{page}?action=unknown").status_code for page in (full, own, others)
        )
        assert invalid == statuses
    assert url("course_log", course.pk) not in as_user(student).get(
        url("course_detail", course.pk)
    ).content.decode()
    with pytest.raises(PermissionDenied):
        services.search_log(teacher)
    with pytest.raises(PermissionDenied):
        services.search_course_log(student, course.pk)
    with pytest.raises(Http404):
        services.search_course_log(teacher, other.pk)
    with pytest.raises(Http404):
        services.identify_people(teacher, [], other)
