"""UC-23 acceptance criteria, including who may not add users."""

import re
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.management import call_command
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from helpers import edit, make_user, url

from assignments.models import Assignment, Submission
from audit.models import Action, Entry
from courses import importing
from courses.importing import MAX_LINES, ListChanged, import_people, plan_import
from courses.models import Course, CourseItem, Enrolment
from courses.rules import STUDENT, TEACHER
from identity import invitations, password_reset
from identity.models import Invitation, User
from identity.rules import parse_people

LIST = "Ayşe Kaya\tayse@example.com\r\nCan Öz\tCan@Example.com"
SITE = "https://lms.example"


@pytest.fixture(autouse=True)
def queue(settings):
    settings.SEND_NOTIFICATIONS_AT_ONCE = False


def save(actor, text=LIST, course=None):
    course_id = course and course.pk
    plan = plan_import(actor, text, course_id=course_id)
    return import_people(
        actor, text, course_id=course_id, seen_version=plan.version, site=SITE
    )


def mistakes(actor, text, course=None):
    plan = plan_import(actor, text, course_id=course and course.pk)
    assert plan.can_save is False
    return {row.person.line: row.mistake for row in plan.mistakes}


# Reading a list, without a database


@pytest.mark.parametrize(
    "line, name, email",
    [
        ("Ayşe Kaya\tayse@example.com", "Ayşe Kaya", "ayse@example.com"),
        ("Ayşe Kaya\tAyse@Example.com\t\t", "Ayşe Kaya", "ayse@example.com"),
        ("  Ayşe \u00a0 Kaya\t ayse@example.com ", "Ayşe Kaya", "ayse@example.com"),
        ("Ayşe Kaya ayse@example.com", "Ayşe Kaya", "ayse@example.com"),
        ("Kaya, Ayşe, ayse@example.com", "Kaya, Ayşe", "ayse@example.com"),
        ("Kaya, Ayşe\tayse@example.com", "Kaya, Ayşe", "ayse@example.com"),
    ],
)
def test_lines_that_can_be_read(line, name, email):
    [person] = parse_people(line)
    assert (person.name, person.email, person.mistake) == (name, email, "")


@pytest.mark.parametrize(
    "line, mistake",
    [
        ("Name\tEmail", "not a valid email"),
        ("ayse@example.com\tAyşe", "not a valid email"),
        ("ayse@example.com", "name is missing"),
        ("\tayse@example.com", "name is missing"),
        ("Can\tyıldız@example.com", "contains “ı”"),
        ("Can\tYILDİZ@example.com", "contains “İ”"),
        ("Can\tcan@gmaıl.com", "contains “ı”"),
        ("Can\t\u200bcan@example.com", "contains a hidden character"),
        ("Ayşe\tKaya\tayse@example.com", "more than two columns"),
        (f"{'x' * 151}\tayse@example.com", "longer than 150"),
        (f"Ayşe\t{'a' * 60}@{'b' * 60}.{'c' * 60}.{'d' * 60}.{'e' * 60}.com", "too long"),
    ],
)
def test_lines_with_mistakes(line, mistake):
    [person] = parse_people(line)
    assert mistake in person.mistake


def test_line_numbers_and_repeated_addresses():
    people = parse_people("\n\nA a@example.com\r\n\r\nB b@example.com\nC A@EXAMPLE.com\n")
    assert [(person.line, person.mistake) for person in people] == [
        (3, ""), (5, ""), (6, "This address is also on line 3."),
    ]


# Saving


def test_new_people_get_accounts_and_are_enrolled(admin, course):
    plan = save(admin, course=course)
    assert (plan.new_count, plan.enrol_count) == (2, 2)
    ayse, can = User.objects.exclude(pk=admin.pk).order_by("pk")
    assert (ayse.name, ayse.email) == ("Ayşe Kaya", "ayse@example.com")
    assert (can.name, can.email) == ("Can Öz", "can@example.com")
    assert can.is_active and not can.is_admin and not can.has_usable_password()
    for user in (ayse, can):
        enrolment = Enrolment.objects.get(user=user, course=course)
        assert enrolment.role == STUDENT and enrolment.is_active and enrolment.joined_at
        entry = Entry.objects.get(subject=user)
        assert (entry.action, entry.actor, entry.new) == (Action.ENROLLED, admin, "Student")


def test_without_a_course_nobody_is_enrolled(admin, course):
    plan = save(admin)
    assert (plan.new_count, plan.enrol_count) == (2, 0)
    assert User.objects.count() == 3 and not Enrolment.objects.exists()


def test_existing_accounts_are_only_enrolled(admin, student, course):
    boss = make_user("Boss", is_admin=True)
    Enrolment.objects.create(user=boss, course=course, role=STUDENT, is_active=False)
    before = list(User.objects.order_by("pk").values())
    text = "Other Name\tSAM@example.com\nBoss\tboss@example.com\nAdmin\tadmin@example.com"
    plan = save(admin, text, course)
    assert (plan.new_count, plan.enrol_count) == (0, 2)  # Sam already was a student
    assert list(User.objects.order_by("pk").values()) == before
    assert Enrolment.objects.filter(course=course, role=STUDENT, is_active=True).count() == 3
    assert set(Entry.objects.values_list("subject__name", "action")) == {
        ("Boss", Action.ENROLLED_AGAIN), ("Admin", Action.ENROLLED),
    }
    assert not Invitation.objects.exists()


def test_people_who_cannot_be_enrolled_are_mistakes(admin, teacher, course):
    make_user("Gone", is_active=False)
    text = "Gone\tgone@example.com\nTess\ttess@example.com"
    assert mistakes(admin, text) == {1: "This user is suspended."}
    assert mistakes(admin, text, course) == {
        1: "This user is suspended.", 2: "This user is a teacher in the course.",
    }


def test_former_teachers_follow_the_rule_for_roles(admin, teacher, course):
    enrolment = Enrolment.objects.get(user=teacher)
    Enrolment.objects.update(is_active=False)
    assert plan_import(admin, "Tess tess@example.com", course_id=course.pk).can_save
    section = course.sections.create(title="W", position=1)
    item = CourseItem.objects.create(section=section, type="assignment", title="E", position=1)
    work = Assignment.objects.create(item=item, due_at=timezone.now(), max_points=5)
    Submission.objects.create(
        assignment=work, enrolment=enrolment, text="x", submitted_at=timezone.now()
    )
    [mistake] = mistakes(admin, "Tess tess@example.com", course).values()
    assert "has work or grades" in mistake


def test_with_one_mistake_nothing_is_saved(admin, course):
    text = LIST + "\nNobody\tnot-an-address"
    plan = plan_import(admin, text, course_id=course.pk)
    with pytest.raises(ListChanged):
        import_people(
            admin, text, course_id=course.pk, seen_version=plan.version, site=SITE
        )
    assert User.objects.count() == 1 and not Enrolment.objects.exists()


def test_a_failure_halfway_saves_nothing(admin, course, monkeypatch):
    def fail(*args):
        raise RuntimeError

    monkeypatch.setattr(importing.audit, "record_all", fail)
    with pytest.raises(RuntimeError):
        save(admin, course=course)
    assert User.objects.count() == 1
    assert not Enrolment.objects.exists() and not Invitation.objects.exists()


def change_text(course):
    return {"text": LIST + "\nNew new@example.com"}


def create_one(course):
    make_user("Can")


def enrol_one(course):
    Enrolment.objects.create(user=User.objects.get(name="Sam"), course=course, role=STUDENT)


def other_course(course):
    other = Course.objects.create(category=course.category, code="X", title="Other")
    return {"course_id": other.pk}


@pytest.mark.parametrize("change", [change_text, create_one, enrol_one, other_course])
def test_only_what_was_shown_is_saved(admin, course, change):
    make_user("Sam")
    values = {"text": LIST + "\nSam sam@example.com", "course_id": course.pk}
    seen = plan_import(admin, **values).version
    values |= change(course) or {}
    before = User.objects.count(), Enrolment.objects.count()
    with pytest.raises(ListChanged) as error:
        import_people(admin, **values, seen_version=seen, site=SITE)
    assert (User.objects.count(), Enrolment.objects.count()) == before
    assert error.value.plan.version == plan_import(admin, **values).version


def test_an_account_created_at_the_last_moment(admin, monkeypatch):
    """After the check, but before the accounts are saved."""
    create_users = importing.create_users

    def create_meanwhile(*args, **kwargs):
        monkeypatch.setattr(importing, "create_users", create_users)
        make_user("Can")
        return create_users(*args, **kwargs)

    monkeypatch.setattr(importing, "create_users", create_meanwhile)
    with pytest.raises(ListChanged) as error, transaction.atomic():
        save(admin)
    assert error.value.plan.new_count == 1
    assert not User.objects.filter(email="ayse@example.com").exists()


def test_limits(admin, course):
    with pytest.raises(ValidationError, match="at most 500"):
        plan_import(admin, "\n".join(f"P p{n}@example.com" for n in range(MAX_LINES + 1)))
    with pytest.raises(ValidationError, match="empty"):
        plan_import(admin, " \n\t\n")
    Course.objects.update(is_archived=True)
    with pytest.raises(ValidationError, match="archived"):
        save(admin, course=course)


def test_long_lists_need_no_more_queries(admin, course):
    def count(prefix, people):
        text = "\n".join(f"P {prefix}{n}@example.com" for n in range(people))
        with CaptureQueriesContext(connection) as queries:
            save(admin, text, course)
        return len(queries)

    assert count("a", 2) == count("b", 100)


# Invitations


def test_invitations_are_queued_without_a_link(admin, mailoutbox):
    save(admin)
    assert not mailoutbox and Invitation.objects.count() == 2
    call_command("send_emails", "--once")
    assert [message.to for message in mailoutbox] == [["ayse@example.com"], ["can@example.com"]]
    assert "Hello Ayşe Kaya" in mailoutbox[0].body
    assert f"{SITE}{url('password_reset')}" in mailoutbox[0].body
    assert not Invitation.objects.exists()


def test_the_link_in_an_invitation_works(admin, client, mailoutbox):
    save(admin)
    invitations.send_queued()
    link = re.search(rf"{SITE}(/password-reset/\S+/\S+/)", mailoutbox[0].body)[1]
    address = client.get(link).url
    password = {"new_password1": "a-long-passphrase", "new_password2": "a-long-passphrase"}
    client.post(address, password)
    assert User.objects.get(email="ayse@example.com").has_usable_password()


def test_no_invitation_for_who_does_not_need_it(admin, mailoutbox):
    save(admin)
    User.objects.filter(email="ayse@example.com").update(is_active=False)
    can = User.objects.get(email="can@example.com")
    can.set_password("a-long-passphrase")
    can.save()
    invitations.send_queued()
    assert not mailoutbox and not Invitation.objects.exists()


def test_failed_invitations_are_tried_again(admin, mailoutbox, monkeypatch):
    save(admin)

    def refuse_ayse(subject, body, sender, to):
        if to == ["ayse@example.com"]:
            raise ConnectionRefusedError
        send_mail(subject, body, sender, to)

    monkeypatch.setattr(invitations, "send_mail", refuse_ayse)
    invitations.send_queued()
    assert [message.to for message in mailoutbox] == [["can@example.com"]]
    monkeypatch.setattr(invitations, "send_mail", send_mail)
    invitations.send_queued()
    assert len(mailoutbox) == 1  # not yet
    Invitation.objects.update(send_after=timezone.now())
    invitations.send_queued()
    assert mailoutbox[1].to == ["ayse@example.com"]


def test_invitations_are_given_up_a_day_after_the_first_attempt(
    admin, mailoutbox, monkeypatch
):
    def fail(*args):
        raise ConnectionRefusedError

    save(admin)
    monkeypatch.setattr(invitations, "send_mail", fail)
    invitations.send_queued()
    now = timezone.now()
    Invitation.objects.update(first_tried_at=now - timedelta(hours=23), send_after=now)
    invitations.send_queued()
    assert Invitation.objects.count() == 2
    Invitation.objects.update(first_tried_at=now - timedelta(hours=25), send_after=now)
    invitations.send_queued()
    assert not mailoutbox and not Invitation.objects.exists()


def test_invitations_are_tried_however_long_the_command_was_stopped(admin, mailoutbox):
    save(admin)
    long_ago = timezone.now() - timedelta(days=30)
    Invitation.objects.update(created_at=long_ago, send_after=long_ago)
    invitations.send_queued()
    assert len(mailoutbox) == 2


def test_password_resets_go_before_invitations(admin, mailoutbox, settings):
    settings.QUEUE_EMAILS = True
    save(admin)
    password_reset.request_password_reset("admin@example.com", SITE)
    call_command("send_emails", "--once")
    assert mailoutbox[0].subject == "Reset your LMS password" and len(mailoutbox) == 3


@pytest.mark.django_db(transaction=True)
def test_in_development_invitations_are_sent_at_once(settings, admin, mailoutbox):
    settings.SEND_NOTIFICATIONS_AT_ONCE = True
    with transaction.atomic():
        save(admin)
        assert not mailoutbox  # it could still fail
    assert len(mailoutbox) == 2


# The page


def test_an_admin_checks_and_saves_a_list(as_user, admin, course):
    client, address = as_user(admin), url("user_import")
    assert address in client.get(url("user_list")).content.decode()
    assert f"{address}?course={course.pk}" in client.get(url("enrol", course.pk)).content.decode()
    page = client.get(f"{address}?course={course.pk}").content.decode()
    assert f'<option value="{course.pk}" selected>' in page

    data = {"people": LIST, "course": course.pk}
    page = client.post(address, data | {"action": "check"}).content.decode()
    assert "Nothing is saved yet. New accounts: 2. Students to enrol: 2." in page
    assert page.count("Will be enrolled") == 2 and User.objects.count() == 1
    seen = re.search(r'name="seen_version" value="(\w+)"', page)[1]
    data |= {"action": "save", "seen_version": seen}
    response = client.post(address, data, follow=True)
    assert response.redirect_chain[-1][0] == url("course_detail", course.pk)
    page = response.content.decode()
    assert "2 users added and invited by email, 2 students enrolled." in page
    assert "Ayşe Kaya" in page
    # A second click changes nothing.
    page = client.post(address, data).content.decode()
    assert "Nothing was saved now" in page and "already a student in this course" in page
    assert User.objects.count() == 3


def test_mistakes_are_shown_with_their_line(as_user, admin):
    data = {"people": "\n\nAyşe\tayse", "action": "check"}
    page = as_user(admin).post(url("user_import"), data).content.decode()
    assert "1 line with a mistake" in page and "Save this list" not in page
    assert "Line 3, ayse: This is not a valid email address." in page
    page = as_user(admin).post(url("user_import"), {"people": " "}).content.decode()
    assert "The list is empty." in page


def test_saving_needs_a_check_first(as_user, admin):
    page = as_user(admin).post(url("user_import"), {"people": LIST, "action": "save"})
    assert "Nothing was saved now" in page.content.decode() and User.objects.count() == 1


def test_names_are_shown_as_text(as_user, admin):
    data = {"people": "<script>x</script>\ta@example.com"}
    page = as_user(admin).post(url("user_import"), data).content.decode()
    assert "<script>x" not in page and "&lt;script&gt;x" in page


@pytest.mark.parametrize("name", ["user_create", "user_edit"])
def test_one_user_cannot_get_such_an_address_either(as_user, admin, student, name):
    address = url(name, *([student.pk] if name == "user_edit" else []))
    data = {"name": "Can", "email": "yıldız@example.com"}
    page = edit(as_user(admin), address, data).content.decode()
    assert "The email address contains “ı”." in page
    assert not User.objects.filter(name="Can").exists()


# Denied access


@pytest.mark.parametrize("who", ["teacher", "student", "outsider"])
def test_only_admins_add_users(who, request, as_user, course):
    user = request.getfixturevalue(who)
    count = User.objects.count()
    client, address = as_user(user), url("user_import")
    assert client.get(address).status_code == 403
    assert client.post(address, {"people": LIST, "action": "save"}).status_code == 403
    for action in (plan_import, save):
        with pytest.raises(PermissionDenied):
            action(user, LIST)
    assert User.objects.count() == count


def test_visitors_and_teachers_see_no_way_in(client, as_user, teacher, course):
    assert client.post(url("user_import"), {"people": LIST}).url.startswith(url("login"))
    page = as_user(teacher).get(url("enrol", course.pk)).content.decode()
    assert url("user_import") not in page
