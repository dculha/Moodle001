"""Rules 73 to 76: sign-in limits, simultaneous edits and queued reset emails."""

import os
import re
import subprocess
import sys
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from helpers import edit, make_user, url

from assignments import services as assignment_services
from courses import content
from courses import services as course_services
from courses.models import Category, Course, Enrolment
from grading import services as grading_services
from grading.models import Grade
from identity import password_reset, sign_in
from identity import services as identity_services
from identity.editing import EditConflict, check_version, get_version
from identity.forms import SetPasswordForm
from identity.models import PasswordResetRequest, SignInFailure, User
from quizzes import services as quiz_services

PASSWORD = "a-long-passphrase"
CONFLICT = "Nothing was saved, because this was changed"
SOMEWHERE = "203.0.113.7"


# Sign-in attempts


@pytest.fixture
def ada(db):
    return User.objects.create_user("ada@example.com", "Ada", PASSWORD)


def attempt(client, email="ada@example.com", password="wrong", address="127.0.0.1"):
    """Return the error, or None after signing in."""
    data = {"username": email, "password": password}
    response = client.post(reverse("login"), data, REMOTE_ADDR=address)
    if response.status_code == 302:
        return None
    [error] = response.context["form"].non_field_errors()
    return error


def make_older(**age):
    SignInFailure.objects.update(created_at=timezone.now() - timedelta(**age))


def test_wrong_passwords_are_limited(client, ada):
    for email in ("ada@example.com", "nobody@example.com"):  # the same without an account
        for _ in range(10):
            assert attempt(client, email) == "The email or password is incorrect."
        for password in ("wrong", PASSWORD):
            assert attempt(client, email, password).startswith("Too many attempts. Try again")
    make_older(minutes=14)
    assert attempt(client, password=PASSWORD) is not None
    make_older(minutes=16)
    assert attempt(client, password=PASSWORD) is None


def test_refused_attempts_do_not_extend_the_wait(client, ada):
    for _ in range(10):
        attempt(client)
    make_older(minutes=14)
    for _ in range(5):
        attempt(client)
    assert SignInFailure.objects.count() == 10


def test_other_spellings_share_the_limit(client, db):
    """The database can find the same account for all of these."""
    User.objects.create_user("ida@example.com", "Ida", PASSWORD)
    for email in ("ida@example.com", "IDA@example.com", "ıda@example.com") * 4:
        error = attempt(client, email)
    assert "Too many" in error


def test_signing_in_starts_the_count_again(client, ada):
    for _ in range(9):
        attempt(client)
    assert attempt(client, password=PASSWORD) is None
    client.logout()
    assert not SignInFailure.objects.exists()


def test_choosing_a_new_password_lifts_the_limit(client, ada):
    for _ in range(11):
        attempt(client)
    data = dict.fromkeys(("new_password1", "new_password2"), "another-long-passphrase")
    form = SetPasswordForm(ada, data)
    assert form.is_valid()
    form.save()
    assert attempt(client, password="another-long-passphrase") is None


def test_simultaneous_attempts_cannot_pass_together(ada):
    """An attempt counts before its password is checked."""
    for _ in range(10):
        sign_in.begin_attempt(ada.email, None)
    with pytest.raises(sign_in.ValidationError):
        sign_in.begin_attempt(ada.email, None)


def test_one_network_cannot_try_many_accounts(client, ada, monkeypatch):
    monkeypatch.setattr(sign_in, "PER_ADDRESS", 3)
    for number in range(3):
        assert "incorrect" in attempt(client, f"u{number}@example.com", address=SOMEWHERE)
    # An account of their own does not start the count again.
    assert "from your network" in attempt(client, password=PASSWORD, address=SOMEWHERE)
    assert attempt(client, password=PASSWORD, address="203.0.113.8") is None


def test_own_success_does_not_clear_the_network(client, ada, monkeypatch):
    monkeypatch.setattr(sign_in, "PER_ADDRESS", 3)
    for number in range(2):
        attempt(client, f"u{number}@example.com", address=SOMEWHERE)
    assert attempt(client, password=PASSWORD, address=SOMEWHERE) is None
    client.logout()
    attempt(client, "u3@example.com", address=SOMEWHERE)
    assert "from your network" in attempt(client, "u4@example.com", address=SOMEWHERE)


@pytest.mark.parametrize(
    "proxies, remote, forwarded, expected",
    [
        (0, SOMEWHERE, "", SOMEWHERE),
        (0, SOMEWHERE, "198.51.100.1", SOMEWHERE),  # anyone can send this header
        (0, "127.0.0.1", "", None),  # a proxy that the settings do not mention
        (0, "", "", None),
        (1, "127.0.0.1", SOMEWHERE, SOMEWHERE),
        (1, "127.0.0.1", f"198.51.100.1, {SOMEWHERE}", SOMEWHERE),
        (2, "127.0.0.1", f"198.51.100.1, {SOMEWHERE}, 10.0.0.1", SOMEWHERE),
        (1, "127.0.0.1", "", None),
        (1, "127.0.0.1", "nonsense", None),
        (0, "::ffff:203.0.113.7", "", SOMEWHERE),
        (0, "2001:db8:1:2:3:4:5:6", "", "2001:db8:1:2::/64"),
    ],
)
def test_client_address(settings, proxies, remote, forwarded, expected):
    settings.PROXY_COUNT = proxies
    meta = {"REMOTE_ADDR": remote, "HTTP_X_FORWARDED_FOR": forwarded}
    assert sign_in.get_client_address(meta) == expected


def test_failures_hold_no_personal_data(client, db):
    attempt(client, "ada@example.com", address=SOMEWHERE)
    keys = list(SignInFailure.objects.values_list("key", flat=True))
    assert len(keys) == 2 and all(re.fullmatch("[0-9a-f]{64}", key) for key in keys)


# Simultaneous edits


def test_version_rule():
    current = {"title": "B", "is_visible": True}
    old = get_version({"title": "A", "is_visible": True})
    check_version(get_version(current), current=current, wanted={"title": "C"})
    check_version(old, current=current, wanted=dict(current))  # already there
    check_version(None, current=current, wanted={"title": "C"})  # not from a form
    for seen in (old, ""):
        with pytest.raises(EditConflict):
            check_version(seen, current=current, wanted={"title": "C", "is_visible": True})


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


def check_conflict(client, address, data, change, get_title, shown="Changed meanwhile"):
    """Open the form, let someone else change the thing, then send the form."""
    seen = client.get(address).context["form"].form_version
    change()
    response = client.post(address, data | {"form_version": seen})
    page = response.content.decode()
    assert CONFLICT in page and "Present values" in page and shown in page
    assert get_title() != "Mine" and 'value="Mine"' in page  # what was typed is kept
    # Saving again replaces them.
    seen = response.context["form"].form_version
    client.post(address, data | {"form_version": seen})
    assert get_title() == "Mine"
    # A double click sends the old version once more.
    assert client.post(address, data | {"form_version": seen}).status_code == 302


def test_two_admins_edit_a_user(as_user, admin, ada):
    def make_admin():
        identity_services.update_user(
            admin, ada.pk, name="Changed meanwhile", email=ada.email, is_admin=True,
            build_absolute_uri=str,
        )

    def get_name():
        ada.refresh_from_db()
        return ada.name

    data = {"name": "Mine", "email": ada.email, "is_admin": "on"}
    check_conflict(as_user(admin), url("user_edit", ada.pk), data, make_admin, get_name)


def test_an_old_page_does_not_restore_a_role(as_user, admin, ada):
    client = as_user(admin)
    address = url("user_edit", ada.pk)
    User.objects.filter(pk=ada.pk).update(is_admin=True)
    seen = client.get(address).context["form"].form_version
    User.objects.filter(pk=ada.pk).update(is_admin=False)
    data = {"name": "Ada L", "email": ada.email, "is_admin": "on", "form_version": seen}
    page = client.post(address, data).content.decode()
    ada.refresh_from_db()
    assert not ada.is_admin and ada.name == "Ada"
    assert re.search(r"<dt>Administrator</dt><dd[^>]*>No</dd>", page)


def test_two_people_edit_a_course(as_user, admin, course):
    def get_title():
        course.refresh_from_db()
        return course.title

    data = {"title": "Mine", "code": "CS101", "category": course.category_id}
    check_conflict(
        as_user(admin), url("course_edit", course.pk), data,
        lambda: course_services.update_course(admin, course.pk, title="Changed meanwhile"),
        get_title,
    )


def test_teachers_are_not_bothered_by_what_they_cannot_edit(as_user, teacher, course):
    client = as_user(teacher)
    address = url("course_edit", course.pk)
    seen = client.get(address).context["form"].form_version
    Course.objects.update(title="Changed", category=Category.objects.create(name="Arts"))
    client.post(address, {"description": "New", "form_version": seen})
    assert Course.objects.get().description == "New"


def test_two_teachers_edit_a_section(as_user, teacher, course, section):
    def get_title():
        section.refresh_from_db()
        return section.title

    ids = course.pk, section.pk
    check_conflict(
        as_user(teacher), url("section_edit", *ids), {"title": "Mine", "is_visible": "on"},
        lambda: content.update_section(
            teacher, *ids, title="Changed meanwhile", is_visible=False
        ),
        get_title,
    )


def make_page(teacher, course, section):
    return content.add_item(
        teacher, course.pk, section.pk, type="page", title="Old", is_visible=True, content="x"
    )


def make_assignment(teacher, course, section):
    return assignment_services.add_assignment(
        teacher, course.pk, section_id=section.pk, title="Old", is_visible=True,
        instructions="", due_at=timezone.now(), max_points=20, accepts_late=True,
    ).item


def make_quiz(teacher, course, section):
    return quiz_services.add_quiz(
        teacher, course.pk, section_id=section.pk, title="Old", is_visible=True,
        instructions="", due_at=timezone.now(), max_attempts=1,
    ).item


@pytest.mark.parametrize(
    "make, page, details",
    [
        (make_page, "item_edit", {"content": "y"}),
        (make_assignment, "assignment_edit", {"due_at": "2090-01-01T12:00", "max_points": "9"}),
        (make_quiz, "quiz_edit", {"due_at": "2090-01-01T12:00", "max_attempts": "2"}),
    ],
)
def test_two_teachers_edit_an_item(as_user, teacher, course, section, make, page, details):
    item = make(teacher, course, section)

    def change():
        type(item).objects.filter(pk=item.pk).update(title="Changed meanwhile")

    def get_title():
        item.refresh_from_db()
        return item.title

    data = {"title": "Mine", "section": section.pk, "is_visible": "on"} | details
    address = url(page, course.pk, item.pk)
    check_conflict(as_user(teacher), address, data, change, get_title)


@pytest.fixture
def notes(teacher, course, section):
    return content.add_item(
        teacher, course.pk, section.pk, type="file", title="Notes", is_visible=True,
        content=SimpleUploadedFile("old.pdf", b"%PDF-1.7 old"),
    )


def new_file(contents=b"%PDF-1.7 new"):
    return SimpleUploadedFile("new.pdf", contents)


@pytest.mark.parametrize("chooses_again", [True, False])
def test_a_file_chosen_before_a_conflict_is_not_lost_unnoticed(
    as_user, teacher, course, section, notes, chooses_again
):
    client = as_user(teacher)
    address = url("item_edit", course.pk, notes.pk)
    seen = client.get(address).context["form"].form_version
    type(notes).objects.filter(pk=notes.pk).update(title="Changed meanwhile")
    data = {"title": "Mine", "section": section.pk, "is_visible": "on"}

    def send(response, **extra):
        """Send what is on the page, as a browser does."""
        page = response.content.decode()
        hidden = dict(re.findall(r'type="hidden" name="(form_version|lost_upload)" value="(.*?)"', page))
        return client.post(address, data | hidden | extra)

    response = client.post(address, data | {"form_version": seen, "content": new_file()})
    assert "Choose the file again. It was not saved." in response.content.decode()

    if chooses_again:
        assert send(response, content=new_file()).status_code == 302
    else:
        response = send(response)
        assert "Your new file was not saved." in response.content.decode()
        notes.refresh_from_db()
        assert notes.title == "Changed meanwhile"
        assert send(response).status_code == 302
    notes.refresh_from_db()
    assert notes.title == "Mine"
    assert notes.file.original_name == ("new.pdf" if chooses_again else "old.pdf")


def test_a_double_click_with_a_new_file_is_no_conflict(
    as_user, teacher, course, section, notes
):
    client = as_user(teacher)
    address = url("item_edit", course.pk, notes.pk)
    seen = client.get(address).context["form"].form_version
    data = {"title": "Notes", "section": section.pk, "is_visible": "on", "form_version": seen}
    for _ in range(2):
        assert client.post(address, data | {"content": new_file()}).status_code == 302
    # Another file with the same name and size is a conflict.
    response = client.post(address, data | {"content": new_file(b"%PDF-1.7 abc")})
    assert CONFLICT in response.content.decode()
    notes.refresh_from_db()
    with notes.file.file.open("rb") as contents:
        assert contents.read() == b"%PDF-1.7 new"


def test_uploading_a_file_again_repairs_missing_contents(
    as_user, teacher, course, section, notes
):
    notes.file.file.storage.delete(notes.file.file.name)
    content.update_item(
        teacher, course.pk, notes.pk, section_id=section.pk, title="Notes", is_visible=True,
        content=SimpleUploadedFile("old.pdf", b"%PDF-1.7 old"),
    )
    notes.refresh_from_db()
    assert notes.file.file.storage.exists(notes.file.file.name)


def test_two_teachers_give_a_grade(as_user, admin, teacher, student, course, section):
    item = make_assignment(teacher, course, section)
    ids = course.pk, item.pk, Enrolment.objects.get(user=student).pk
    client = as_user(teacher)
    address = url("grade", *ids)
    seen = client.get(address).context["form"].form_version
    grading_services.save_grade(
        admin, *ids, points=Decimal("17.5"), feedback="Fine", seen_version=""
    )
    data = {"points": "3", "feedback": "Typed", "seen_version": "", "form_version": seen}
    response = client.post(address, data)
    page = response.content.decode()
    assert CONFLICT in page and "17.50" in page and "Typed" in page and "given by Admin" in page
    assert Grade.objects.get().points == Decimal("17.5")
    data["form_version"] = response.context["form"].form_version
    client.post(address, data)
    assert Grade.objects.get().points == 3


def test_a_page_without_a_version_is_refused(as_user, teacher, course, section):
    response = as_user(teacher).post(
        url("section_edit", course.pk, section.pk), {"title": "Mine"}
    )
    assert CONFLICT in response.content.decode()


def test_present_values_are_shown_as_text(as_user, teacher, course, section):
    bad = "<script>alert(1)</script>"
    content.update_section(teacher, course.pk, section.pk, title=bad, is_visible=True)
    response = as_user(teacher).post(
        url("section_edit", course.pk, section.pk), {"title": "Mine"}
    )
    page = response.content.decode()
    assert "&lt;script&gt;" in page and bad not in page


def test_the_forms_still_work_for_new_things(as_user, teacher, course):
    address = url("section_create", course.pk)
    assert 'name="form_version"' not in as_user(teacher).get(address).content.decode()
    edit(as_user(teacher), address, {"title": "New"})
    assert course.sections.get().title == "New"


# Password reset emails


@pytest.fixture
def queue(settings):
    settings.QUEUE_EMAILS = True


def ask(client, email):
    return client.post(reverse("password_reset"), {"email": email})


def test_the_page_does_the_same_with_and_without_an_account(client, ada, queue, mailoutbox):
    done = []
    for email in ("ada@example.com", "nobody@example.com"):
        with CaptureQueriesContext(connection) as queries:
            assert ask(client, email).url == reverse("password_reset_done")
        done.append([re.sub(r"'[^']*'", "", query["sql"]) for query in queries])
    assert done[0] == done[1] and mailoutbox == []
    password_reset.send_queued()
    assert [message.to for message in mailoutbox] == [["ada@example.com"]]
    assert not PasswordResetRequest.objects.exists()


def test_the_emailed_link_works(client, ada, queue, mailoutbox):
    ask(client, "Ada@example.com")
    call_command("send_emails", "--once")
    [message] = mailoutbox
    assert message.subject == "Reset your LMS password" and "Ada" in message.body
    link = re.search(r"http://testserver(/\S+)", message.body)[1]
    form = client.get(link).url
    new = "another-long-passphrase"
    client.post(form, {"new_password1": new, "new_password2": new})
    assert attempt(client, password=new) is None


def test_someone_suspended_meanwhile_gets_nothing(client, ada, queue, mailoutbox):
    ask(client, ada.email)
    User.objects.update(is_active=False)
    password_reset.send_queued()
    assert mailoutbox == [] and not PasswordResetRequest.objects.exists()


def test_failed_emails_are_tried_again(client, ada, queue, monkeypatch, mailoutbox):
    make_user("Bob")
    ask(client, ada.email)
    ask(client, "bob@example.com")
    send = mail.send_mail

    def refuse_ada(subject, body, sender, to):
        if to == ["ada@example.com"]:
            raise ConnectionRefusedError
        send(subject, body, sender, to)

    monkeypatch.setattr(password_reset, "send_mail", refuse_ada)
    password_reset.send_queued()
    assert [message.to for message in mailoutbox] == [["bob@example.com"]]
    monkeypatch.setattr(password_reset, "send_mail", send)
    password_reset.send_queued()
    assert len(mailoutbox) == 1  # not yet
    PasswordResetRequest.objects.update(send_after=timezone.now())
    password_reset.send_queued()
    assert mailoutbox[1].to == ["ada@example.com"]


def test_old_requests_are_given_up(client, ada, queue, mailoutbox):
    ask(client, ada.email)
    PasswordResetRequest.objects.update(created_at=timezone.now() - timedelta(hours=25))
    password_reset.send_queued()
    assert mailoutbox == [] and not PasswordResetRequest.objects.exists()


def test_without_a_queue_a_failure_does_not_show(client, ada, monkeypatch):
    def fail(*args):
        raise ConnectionRefusedError

    monkeypatch.setattr(password_reset, "send_mail", fail)
    assert ask(client, ada.email).url == reverse("password_reset_done")


def test_emails_are_queued_outside_development():
    for debug, expected in (("0", "True"), ("1", "False")):
        env = os.environ | {"LMS_DEBUG": debug, "LMS_SECRET_KEY": "x", "LMS_ALLOWED_HOSTS": "a.example"}
        code = "from config import settings; print(settings.QUEUE_EMAILS)"
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
        )
        assert result.stdout.strip() == expected
