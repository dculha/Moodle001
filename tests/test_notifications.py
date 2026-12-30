"""UC-20 acceptance criteria, including who gets no email."""

import os
import subprocess
import sys
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.mail import send_mail
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone
from helpers import make_user, url

from announcements import services as announcement_services
from announcements.models import Announcement
from assignments import services as assignment_services
from courses import content
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rules import STUDENT, TEACHER
from grading import services as grading_services
from identity import password_reset
from identity.models import User
from notifications import services
from notifications.models import Notification, NotificationSettings


@pytest.fixture(autouse=True)
def queue(settings):
    settings.SEND_NOTIFICATIONS_AT_ONCE = False
    settings.QUEUE_EMAILS = True
    settings.SITE_URL = "https://lms.example"


@pytest.fixture
def work_ids(teacher, student, course):
    section = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    item = assignment_services.add_assignment(
        teacher, course.pk, section_id=section.pk, title="Essay", is_visible=True,
        instructions="", due_at=timezone.now(), max_points=20, accepts_late=True,
    ).item
    return course.pk, item.pk, Enrolment.objects.get(user=student).pk


def post(author, course, title="Room change"):
    return announcement_services.add_announcement(
        author, course.pk, title=title, text="Secret room 5"
    )


def give(teacher, ids, points="13.37"):
    grading_services.save_grade(
        teacher, *ids, points=Decimal(points), feedback="Private words", seen_version=""
    )


def release(teacher, ids):
    grading_services.release_grades(teacher, *ids[:2])


def sent(mailoutbox):
    """Send what waits and return who got something, in order."""
    mailoutbox.clear()
    services.send_queued()
    return [message.to[0].split("@")[0] for message in mailoutbox]


# What is sent


def test_released_grade_is_emailed_without_the_grade(teacher, student, work_ids, mailoutbox):
    give(teacher, work_ids)
    assert sent(mailoutbox) == []  # not released yet
    release(teacher, work_ids)
    assert sent(mailoutbox) == ["sam"]
    [message] = mailoutbox
    assert message.subject == "Programming: your grade for Essay"
    assert "https://lms.example" + url("assignment_detail", *work_ids[:2]) in message.body
    assert "https://lms.example" + url("profile") in message.body
    assert "13" not in message.subject + message.body.replace(url("assignment_detail", *work_ids[:2]), "")
    assert "Private words" not in message.body
    assert not Notification.objects.exists() and sent(mailoutbox) == []


def test_only_new_releases_are_emailed(teacher, student, work_ids, mailoutbox):
    give(teacher, work_ids)
    release(teacher, work_ids)
    assert sent(mailoutbox) == ["sam"]
    give(teacher, work_ids, points="15")
    release(teacher, work_ids)
    assert sent(mailoutbox) == []  # a changed grade
    grading_services.remove_grade(teacher, *work_ids)
    give(teacher, work_ids)
    release(teacher, work_ids)
    assert sent(mailoutbox) == ["sam"]


def test_announcement_is_emailed_to_all_but_the_author(
    teacher, student, admin, course, mailoutbox
):
    Enrolment.objects.create(user=make_user("Cleo"), course=course, role=TEACHER)
    announcement = post(teacher, course)
    assert sorted(sent(mailoutbox)) == ["cleo", "sam"]
    message = mailoutbox[0]
    assert message.subject == "Programming: Room change"
    link = url("announcement_detail", course.pk, announcement.pk)
    assert "https://lms.example" + link in message.body and "Secret" not in message.body
    announcement_services.update_announcement(
        teacher, course.pk, announcement.pk, title="Changed", text="x"
    )
    assert sent(mailoutbox) == []
    post(admin, course)  # not enrolled
    assert sorted(sent(mailoutbox)) == ["cleo", "sam", "tess"]


def test_titles_cannot_break_the_email(teacher, student, course, mailoutbox):
    post(teacher, course, title="Room\r\nBcc: all@example.com & <b>more</b>")
    assert sent(mailoutbox) == ["sam"]
    assert mailoutbox[0].subject == "Programming: Room Bcc: all@example.com & <b>more</b>"
    assert mailoutbox[0].recipients() == ["sam@example.com"]


# Who gets nothing


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize(
    "change",
    ["suspended", "unenrolled", "course_hidden", "item_hidden", "section_hidden", "turned_off"],
)
def test_no_email_without_access(teacher, student, course, work_ids, mailoutbox, when, change):
    """Both when posting and while the email waits."""
    only_grades = change in ("item_hidden", "section_hidden")

    def apply():
        if change == "suspended":
            User.objects.filter(pk=student.pk).update(is_active=False)
        elif change == "unenrolled":
            Enrolment.objects.filter(user=student).update(is_active=False)
        elif change == "turned_off":
            services.save_settings(student, grades=False, announcements=False)
        else:
            model = {"course": Course, "item": CourseItem, "section": Section}[change[:-7]]
            model.objects.update(is_visible=False)

    give(teacher, work_ids)
    if when == "before":
        apply()
    release(teacher, work_ids)
    post(teacher, course)
    if when == "after":
        apply()
    assert sent(mailoutbox) == (["sam"] if only_grades else [])
    assert not only_grades or "announcement" in mailoutbox[0].body
    assert not Notification.objects.exists()


def test_what_is_hidden_is_not_emailed_later(teacher, student, course, work_ids, mailoutbox):
    Course.objects.update(is_visible=False)
    give(teacher, work_ids)
    release(teacher, work_ids)
    post(teacher, course)
    Course.objects.update(is_visible=True)
    assert sent(mailoutbox) == []


def test_nothing_is_sent_about_what_is_gone(teacher, student, course, work_ids, mailoutbox):
    give(teacher, work_ids)
    release(teacher, work_ids)
    grading_services.remove_grade(teacher, *work_ids)
    announcement = post(teacher, course)
    announcement_services.delete_announcement(teacher, course.pk, announcement.pk)
    assert not Announcement.objects.exists() and not Notification.objects.exists()
    post(teacher, course)
    Course.objects.update(is_archived=True)
    assert sent(mailoutbox) == []


def test_a_failed_change_queues_nothing(teacher, student, course):
    with pytest.raises(RuntimeError), transaction.atomic():
        post(teacher, course)
        raise RuntimeError
    assert not Notification.objects.exists()


# Settings


def test_each_kind_is_turned_off_on_the_profile(
    as_user, teacher, student, course, work_ids, mailoutbox
):
    client = as_user(student)
    page = client.get(url("profile")).content.decode()
    assert "Email me when" in page and page.count("checked") == 2
    address = url("notification_settings")
    page = client.post(address, {"announcements": "on"}, follow=True).content.decode()
    assert "Your email settings were saved." in page and page.count("checked") == 1
    give(teacher, work_ids)
    release(teacher, work_ids)
    post(teacher, course)
    assert sent(mailoutbox) == ["sam"] and "announcement" in mailoutbox[0].body
    client.post(address, {"grades": "on"})
    post(teacher, course)
    assert sent(mailoutbox) == []


def test_settings_are_ones_own(as_user, client, student, outsider):
    address = url("notification_settings")
    assert client.post(address, {}).url.startswith(url("login"))
    as_user(outsider).get(address)
    assert not NotificationSettings.objects.exists()
    as_user(outsider).post(address, {"user": student.pk})
    assert services.get_settings(student) == {"grades": True, "announcements": True}
    assert services.get_settings(outsider) == {"grades": False, "announcements": False}


# The queue


def test_only_failed_emails_are_sent_again(
    teacher, student, course, monkeypatch, mailoutbox
):
    Enrolment.objects.create(user=make_user("Nora"), course=course, role=STUDENT)

    def refuse_sam(subject, body, sender, to):
        if to == ["sam@example.com"]:
            raise ConnectionRefusedError
        send_mail(subject, body, sender, to)

    monkeypatch.setattr(services, "send_mail", refuse_sam)
    post(teacher, course)
    assert sent(mailoutbox) == ["nora"]
    monkeypatch.setattr(services, "send_mail", send_mail)
    assert sent(mailoutbox) == []  # not yet
    Notification.objects.update(send_after=timezone.now())
    assert sent(mailoutbox) == ["sam"]


def test_retries_do_not_hold_up_those_not_tried_yet(teacher, student, course, monkeypatch):
    """Also when so many fail slowly that the first are due again before the last."""
    Enrolment.objects.create(user=make_user("Nora"), course=course, role=STUDENT)
    post(teacher, course)
    tried = []

    def time_out(subject, body, sender, to):
        tried.append(to[0])
        Notification.objects.filter(enrolment__user__email=to[0]).update(
            send_after=timezone.now()  # due again already
        )
        raise TimeoutError

    monkeypatch.setattr(services, "send_mail", time_out)
    for _ in range(4):
        services.handle_next()
    assert tried == ["sam@example.com", "nora@example.com"] * 2


def test_old_notifications_are_given_up(teacher, student, course, mailoutbox):
    post(teacher, course)
    Notification.objects.update(created_at=timezone.now() - timedelta(hours=25))
    assert sent(mailoutbox) == [] and not Notification.objects.exists()


def test_a_claimed_email_is_not_sent_twice(teacher, student, course, monkeypatch):
    """Another process that looks while the first is still sending finds nothing."""
    found = []
    monkeypatch.setattr(services, "send_mail", lambda *args: found.append(services.handle_next()))
    post(teacher, course)
    services.send_queued()
    assert found == [False]


def test_password_resets_go_first(teacher, student, course, monkeypatch, mailoutbox):
    for name in ("Nora", "Omar"):
        Enrolment.objects.create(user=make_user(name), course=course, role=STUDENT)
    post(teacher, course)

    def send(*args):
        """Someone asks for a new password while the notifications are being sent."""
        if len(mailoutbox) == 0:
            password_reset.request_password_reset("tess@example.com", "https://lms.example")
        send_mail(*args)

    monkeypatch.setattr(services, "send_mail", send)
    call_command("send_emails", "--once")
    subjects = [message.subject for message in mailoutbox]
    assert len(subjects) == 4 and subjects[1] == "Reset your LMS password"


@pytest.mark.django_db(transaction=True)
def test_without_a_queue_emails_are_sent_at_once(settings, teacher, student, course, mailoutbox):
    settings.SEND_NOTIFICATIONS_AT_ONCE = True
    with transaction.atomic():
        post(teacher, course)
        assert mailoutbox == []  # it could still fail
    assert [message.to for message in mailoutbox] == [["sam@example.com"]]


def test_a_notification_is_about_one_thing(student):
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(
            enrolment=Enrolment.objects.get(user=student), created_at=now, send_after=now
        )


def read_setting(name, **variables):
    """What a new process makes of these environment variables."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("LMS_")}
    return subprocess.run(
        [sys.executable, "-c", f"from config import settings; print(settings.{name})"],
        env=env | {"LMS_SECRET_KEY": "x"} | variables,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "debug, hosts, site, expected",
    [
        ("1", "", "", "http://localhost:8000"),
        ("0", "lms.example,other.example", "", "https://lms.example"),
        ("0", ".lms.example", "", "https://lms.example"),
        ("0", "*", "https://learn.example/", "https://learn.example"),
    ],
)
def test_site_address(debug, hosts, site, expected):
    result = read_setting(
        "SITE_URL", LMS_DEBUG=debug, LMS_ALLOWED_HOSTS=hosts, LMS_SITE_URL=site
    )
    assert result.stdout.strip() == expected


@pytest.mark.parametrize(
    "hosts, site",
    [("*", ""), ("localhost,lms.example", ""), ("127.0.0.1", ""), ("", ""), ("a.example", "a.example")],
)
def test_the_site_does_not_start_without_a_usable_address(hosts, site):
    result = read_setting("SITE_URL", LMS_DEBUG="0", LMS_ALLOWED_HOSTS=hosts, LMS_SITE_URL=site)
    assert result.returncode != 0 and "LMS_SITE_URL" in result.stderr


@pytest.mark.parametrize(
    "debug, queue, expected", [("1", "0", "True"), ("1", "1", "False"), ("0", "0", "False")]
)
def test_pages_only_send_notifications_in_development(debug, queue, expected):
    result = read_setting(
        "SEND_NOTIFICATIONS_AT_ONCE",
        LMS_DEBUG=debug, LMS_QUEUE_EMAILS=queue, LMS_ALLOWED_HOSTS="a.example",
    )
    assert result.stdout.strip() == expected
