"""UC-15 acceptance criteria, including denied access."""

import threading

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone
from helpers import url, wait_until_blocked

from audit.models import Entry
from courses import services
from courses.models import Course, Enrolment
from courses.rules import (
    JOIN_CODE_LETTERS,
    STUDENT,
    TEACHER,
    format_join_code,
    normalise_join_code,
)

REFUSED = "This code does not work."


@pytest.fixture
def code(teacher, course):
    return services.turn_on_join_code(teacher, course.pk).join_code


def post_code(client, code):
    return client.post(url("join"), {"code": code}, follow=True).content.decode()


# Rules, without a database


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("ABCDEFGH23", "ABCDEFGH23"),
        (" abcde-fgh23 ", "ABCDEFGH23"),
        ("abc de\tfgh 23", "ABCDEFGH23"),
        ("ABCDEFGH2", None),
        ("ABCDEFGH234", None),
        ("ABCDEFGHO0", None),  # look-alikes are never used
        ("ＡＢＣＤＥＦＧＨ２３", None),  # full-width letters
        ("", None),
        ("-", None),
    ],
)
def test_typed_codes(typed, expected):
    assert normalise_join_code(typed) == expected


def test_code_format():
    assert format_join_code("ABCDEFGH23") == "ABCDE-FGH23"
    assert not set("O0I1L") & set(JOIN_CODE_LETTERS)


# The code


def test_teacher_turns_the_code_on_replaces_it_and_turns_it_off(as_user, teacher, course):
    client = as_user(teacher)
    page = url("join_code", course.pk)
    assert page in client.get(url("course_detail", course.pk)).content.decode()
    assert "The join code is off." in client.get(page).content.decode()

    def act(action):
        shown = client.post(page, {"action": action}, follow=True).content.decode()
        code = Course.objects.get().join_code
        assert code is None or format_join_code(code) in shown
        return code

    first = act("on")
    assert len(first) == 10 and set(first) <= set(JOIN_CODE_LETTERS)
    assert act("on") == first  # a double click does not replace it
    second = act("replace")
    assert second != first
    assert act("unknown") == second
    assert act("off") is None
    assert act("off") is None


def test_hidden_course_warns_that_nobody_can_join(as_user, teacher, course, code):
    Course.objects.update(is_visible=False)
    page = as_user(teacher).get(url("join_code", course.pk)).content.decode()
    assert "Nobody can join yet" in page


# Joining


def test_user_joins_from_the_dashboard(as_user, teacher, outsider, course, code):
    client = as_user(outsider)
    assert client.get(url("course_detail", course.pk)).status_code == 404
    assert url("join") in client.get(url("dashboard")).content.decode()
    page = post_code(client, format_join_code(code).lower())
    assert "You joined Programming." in page
    enrolment = Enrolment.objects.get(user=outsider)
    assert (enrolment.role, enrolment.is_active) == (STUDENT, True)
    assert enrolment.joined_at <= timezone.now()
    entry = Entry.objects.get()
    assert (entry.action, entry.actor, entry.subject) == ("enrolled", outsider, outsider)
    assert (entry.new, entry.details) == ("Student", "Joined with a code")
    log = as_user(teacher).get(url("course_log", course.pk)).content.decode()
    assert "Joined with a code" in log and "olga@example.com" in log


@pytest.mark.parametrize("reason", ["wrong", "replaced", "off", "hidden", "archived", "null"])
def test_codes_that_do_not_work_all_say_the_same(
    as_user, teacher, outsider, course, code, reason
):
    if reason == "wrong":
        code = "ABCDEFGH23"
    elif reason == "replaced":
        services.turn_on_join_code(teacher, course.pk, replace=True)
    elif reason == "off":
        services.turn_off_join_code(teacher, course.pk)
    elif reason == "hidden":
        Course.objects.update(is_visible=False)
    elif reason == "archived":
        Course.objects.update(is_archived=True)
    client = as_user(outsider)
    page = post_code(client, "\0" * 10 if reason == "null" else code)
    assert "Programming" not in page
    assert reason == "null" or REFUSED in page
    assert not Enrolment.objects.filter(user=outsider).exists()
    assert not Entry.objects.exists()


def test_course_without_a_code_cannot_be_joined(outsider, course):
    for empty in ("", " ", "-", "None"):
        with pytest.raises(ValidationError, match=REFUSED):
            services.join_course(outsider, empty)


def test_members_stay_as_they_are(as_user, teacher, student, code):
    for user, role in ((teacher, TEACHER), (student, STUDENT)):
        assert "You are already in this course." in post_code(as_user(user), code)
        assert Enrolment.objects.get(user=user).role == role


@pytest.mark.parametrize("role", [STUDENT, TEACHER])
def test_unenrolled_users_cannot_come_back_with_a_code(
    as_user, admin, teacher, outsider, course, code, role
):
    enrolment = services.enrol(admin, course.pk, email=outsider.email, role=role)
    services.unenrol(admin, course.pk, enrolment.pk)
    assert "You were unenrolled from this course." in post_code(as_user(outsider), code)
    enrolment.refresh_from_db()
    assert not enrolment.is_active and enrolment.role == role
    services.enrol(admin, course.pk, email=outsider.email, role=role)
    assert as_user(outsider).get(url("course_detail", course.pk)).status_code == 200


def test_students_stay_when_the_code_is_turned_off(teacher, outsider, course, code):
    services.join_course(outsider, code)
    services.turn_off_join_code(teacher, course.pk)
    assert Enrolment.objects.get(user=outsider).is_active


@pytest.mark.django_db(transaction=True)
def test_joining_twice_at_once(outsider, code):
    refused = []

    def run():
        try:
            services.join_course(outsider, code)
        except ValidationError as error:
            refused.append(error.messages[0])
        finally:
            connection.close()

    threads = [threading.Thread(target=run, daemon=True) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert refused == ["You are already in this course."] * 3
    assert Enrolment.objects.filter(user=outsider).count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("change", ["off", "replaced", "archived"])
def test_joining_waits_for_a_change_to_the_course(admin, outsider, course, code, change):
    refused = []

    def run():
        try:
            services.join_course(outsider, code)
        except ValidationError as error:
            refused.append(error.messages[0])
        finally:
            connection.close()

    thread = threading.Thread(target=run, daemon=True)
    with transaction.atomic():
        if change == "archived":
            services.set_course_archived(admin, course.pk, is_archived=True)
        elif change == "off":
            services.turn_off_join_code(admin, course.pk)
        else:
            services.turn_on_join_code(admin, course.pk, replace=True)
        thread.start()
        wait_until_blocked(thread)
    thread.join(timeout=10)
    assert len(refused) == 1 and REFUSED in refused[0]
    assert not Enrolment.objects.filter(user=outsider).exists()


# Denied access


def test_only_managers_see_and_change_the_code(
    as_user, client, admin, teacher, student, outsider, course, code
):
    page = url("join_code", course.pk)
    assert client.get(page).url.startswith(url("login"))
    assert client.get(url("join")).url.startswith(url("login"))
    shown = format_join_code(code)
    for user, status in ((student, 403), (outsider, 404)):
        client = as_user(user)
        assert client.get(page).status_code == status
        for action in ("on", "replace", "off"):
            assert client.post(page, {"action": action}).status_code == status
    detail = as_user(student).get(url("course_detail", course.pk)).content.decode()
    assert page not in detail and shown not in detail and code not in detail
    for user in (admin, teacher):
        assert shown in as_user(user).get(page).content.decode()
    for service in (services.turn_on_join_code, services.turn_off_join_code):
        with pytest.raises(PermissionDenied):
            service(student, course.pk)
        with pytest.raises(Http404):
            service(outsider, course.pk)
    assert Course.objects.get().join_code == code


def test_archived_course_keeps_its_code(as_user, teacher, course, code):
    Course.objects.update(is_archived=True)
    client = as_user(teacher)
    page = client.get(url("join_code", course.pk)).content.decode()
    assert "archived" in page and "Turn off" not in page
    for action in ("replace", "off"):
        client.post(url("join_code", course.pk), {"action": action})
    assert Course.objects.get().join_code == code
