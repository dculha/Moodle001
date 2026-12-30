"""UC-14 acceptance criteria, including denied access."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone
from helpers import make_user, url

from announcements import services, views
from announcements.models import Announcement
from courses.models import Course, Enrolment
from courses.rules import STUDENT, TEACHER

DATA = {"title": "Room change", "text": "We meet in **room 5**."}


@pytest.fixture
def announcement(teacher, course):
    return services.add_announcement(teacher, course.pk, **DATA)


@pytest.fixture
def ids(course, announcement):
    return course.pk, announcement.pk


@pytest.fixture
def other_course(category):
    return Course.objects.create(category=category, code="X9", title="Other", is_visible=True)


def page_of(client, name, *args):
    return client.get(url(name, *args)).content.decode()


def make_older(announcement, **age):
    Announcement.objects.filter(pk=announcement.pk).update(
        created_at=timezone.now() - timedelta(**age)
    )


# Posting and changing


def test_teacher_posts_from_the_course_page(as_user, teacher, student, course):
    client = as_user(teacher)
    form = url("announcement_create", course.pk)
    assert form in page_of(client, "course_detail", course.pk)
    page = client.post(form, DATA, follow=True).content.decode()
    assert "Room change was posted." in page and "once the course is visible" not in page
    announcement = Announcement.objects.get()
    assert (announcement.author, announcement.edited_at) == (teacher, None)
    client = as_user(student)
    link = url("announcement_detail", course.pk, announcement.pk)
    for name, args in (("dashboard", []), ("course_detail", [course.pk])):
        page = page_of(client, name, *args)
        assert link in page and "Tess" in page and "Edited" not in page
    assert "<strong>room 5</strong>" in client.get(link).content.decode()
    assert "<strong>room 5</strong>" in page_of(client, "announcement_list", course.pk)


def test_posting_in_a_hidden_course_says_so(as_user, teacher, course):
    Course.objects.update(is_visible=False)
    response = as_user(teacher).post(url("announcement_create", course.pk), DATA, follow=True)
    assert "Students see it once the course is visible, but are not emailed" in response.content.decode()


@pytest.mark.parametrize("field, value", [("title", ""), ("title", "x" * 201), ("text", " ")])
def test_title_and_text_are_required(as_user, teacher, course, field, value):
    response = as_user(teacher).post(
        url("announcement_create", course.pk), DATA | {field: value}
    )
    assert field in response.context["form"].errors
    assert not Announcement.objects.exists()


def test_a_colleague_edits(as_user, course, announcement, ids):
    colleague = make_user("Cleo")
    Enrolment.objects.create(user=colleague, course=course, role=TEACHER)
    newer = services.add_announcement(colleague, course.pk, title="Newer", text="x")
    client = as_user(colleague)
    page = url("announcement_edit", *ids)
    assert "We meet in **room 5**." in client.get(page).content.decode()
    client.post(page, DATA)
    announcement.refresh_from_db()
    assert announcement.edited_at is None  # nothing changed
    response = client.post(page, DATA | {"text": "Room 6"}, follow=True)
    shown = response.content.decode()
    assert "Room 6" in shown and "Edited" in shown and "Tess" in shown
    assert list(services.list_announcements(colleague, course.pk)) == [newer, announcement]


def test_deleting_asks_first(as_user, admin, ids):
    client = as_user(admin)
    page = url("announcement_delete", *ids)
    assert "Delete Room change?" in client.get(page).content.decode()
    assert Announcement.objects.exists()
    assert "Room change was deleted." in client.post(page, follow=True).content.decode()
    assert not Announcement.objects.exists()


def test_text_cannot_contain_html(as_user, teacher, student, course):
    bad = "<script>alert(1)</script>"
    pk = services.add_announcement(teacher, course.pk, title=bad, text=bad).pk
    client = as_user(student)
    for name, args in (
        ("dashboard", []),
        ("course_detail", [course.pk]),
        ("announcement_list", [course.pk]),
        ("announcement_detail", [course.pk, pk]),
    ):
        assert bad not in page_of(client, name, *args)


# Where they appear


def test_course_page_shows_the_latest(as_user, teacher, student, course):
    for number in range(5):
        services.add_announcement(teacher, course.pk, title=f"News {number}", text="x")
    client = as_user(student)
    entries = services.list_latest(student, course.pk)
    assert [entry.title for entry in entries] == ["News 4", "News 3", "News 2"]
    page = page_of(client, "course_detail", course.pk)
    assert "News 2" in page and "News 1" not in page
    assert url("announcement_list", course.pk) in page


def test_list_has_pages(as_user, monkeypatch, teacher, student, course, announcement):
    monkeypatch.setattr(views, "ANNOUNCEMENTS_PER_PAGE", 1)
    services.add_announcement(teacher, course.pk, title="Newer", text="x")
    client = as_user(student)
    page = page_of(client, "announcement_list", course.pk)
    assert "Newer" in page and "Room change" not in page and "Page 1 of 2" in page
    page = client.get(url("announcement_list", course.pk) + "?page=2").content.decode()
    assert "Room change" in page


def test_dashboard_shows_recent_news_of_own_courses(
    as_user, admin, teacher, student, course, other_course, announcement
):
    services.add_announcement(admin, other_course.pk, title="Elsewhere", text="x")
    old = services.add_announcement(teacher, course.pk, title="Old", text="x")
    make_older(old, days=15)
    almost_old = services.add_announcement(teacher, course.pk, title="Almost", text="x")
    make_older(almost_old, days=13)

    def titles(user=student):
        return [entry.title for entry in services.list_recent(user)]

    assert titles() == titles(teacher) == ["Room change", "Almost"]
    assert titles(admin) == []  # takes and teaches nothing
    enrolment = Enrolment.objects.create(user=student, course=other_course, role=STUDENT)
    assert titles() == ["Elsewhere", "Room change", "Almost"]
    page = page_of(as_user(student), "dashboard")
    assert "Elsewhere" in page and "Other" in page
    Course.objects.filter(pk=other_course.pk).update(is_visible=False)
    assert "Elsewhere" not in titles()
    Course.objects.filter(pk=other_course.pk).update(is_visible=True)
    Enrolment.objects.filter(pk=enrolment.pk).update(is_active=False)
    assert "Elsewhere" not in titles()
    for _ in range(9):
        services.add_announcement(teacher, course.pk, title="More", text="x")
    assert len(titles()) == 5
    Course.objects.update(is_archived=True)
    assert titles() == [] and "Recent announcements" not in page_of(as_user(student), "dashboard")


def test_announcement_stays_when_the_author_leaves(as_user, teacher, student, course, ids):
    Enrolment.objects.filter(user=teacher).update(is_active=False)
    type(teacher).objects.filter(pk=teacher.pk).update(is_active=False)
    page = page_of(as_user(student), "announcement_detail", *ids)
    assert "Room change" in page and "Tess" in page


def test_number_of_queries_does_not_grow(
    as_user, teacher, student, course, django_assert_max_num_queries
):
    for number in range(10):
        services.add_announcement(teacher, course.pk, title=f"News {number}", text="x")
    client = as_user(student)
    with django_assert_max_num_queries(8):
        client.get(url("announcement_list", course.pk))
    with django_assert_max_num_queries(12):
        client.get(url("dashboard"))


# Denied access


def test_students_only_read(as_user, student, course, ids):
    client = as_user(student)
    for name, args in (
        ("announcement_create", ids[:1]),
        ("announcement_edit", ids),
        ("announcement_delete", ids),
    ):
        page = url(name, *args)
        assert client.get(page).status_code == client.post(page, DATA).status_code == 403
        for shown in ("course_detail", "announcement_list"):
            assert page not in page_of(client, shown, course.pk)
    for change in (
        lambda: services.add_announcement(student, course.pk, **DATA),
        lambda: services.update_announcement(student, *ids, **DATA),
        lambda: services.delete_announcement(student, *ids),
    ):
        with pytest.raises(PermissionDenied):
            change()
    assert Announcement.objects.count() == 1


@pytest.mark.parametrize("visitor", ["outsider", "other_teacher", "student"])
def test_others_do_not_learn_that_an_announcement_exists(
    as_user, visitor, student, other_course, ids
):
    user = student
    if visitor == "student":
        Course.objects.update(is_visible=False)
    else:
        user = make_user("Olga")
    if visitor == "other_teacher":
        Enrolment.objects.create(user=user, course=other_course, role=TEACHER)
    client = as_user(user)
    assert client.get(url("announcement_list", ids[0])).status_code == 404
    for name in ("announcement_detail", "announcement_edit", "announcement_delete"):
        assert client.get(url(name, *ids)).status_code == 404
        assert client.post(url(name, *ids), DATA).status_code in (404, 405)
    assert "Room change" not in page_of(client, "dashboard")
    assert Announcement.objects.exists()


def test_signing_in_is_needed(client, ids):
    for name in ("announcement_detail", "announcement_edit", "announcement_delete"):
        assert client.get(url(name, *ids)).url.startswith(url("login"))
    for name in ("announcement_list", "announcement_create"):
        assert client.get(url(name, ids[0])).url.startswith(url("login"))


def test_announcement_is_only_reached_through_its_own_course(
    as_user, teacher, other_course, announcement
):
    Enrolment.objects.create(user=teacher, course=other_course, role=TEACHER)
    ids = other_course.pk, announcement.pk
    assert as_user(teacher).get(url("announcement_detail", *ids)).status_code == 404
    with pytest.raises(Http404):
        services.delete_announcement(teacher, *ids)


def test_archived_course_is_read_only(as_user, teacher, course, ids):
    Course.objects.update(is_archived=True)
    client = as_user(teacher)
    page = page_of(client, "announcement_list", course.pk)
    assert "Room change" in page and "Post announcement" not in page and "Delete" not in page
    client.post(url("announcement_create", course.pk), DATA)
    client.post(url("announcement_edit", *ids), DATA | {"title": "Changed"})
    client.post(url("announcement_delete", *ids))
    with pytest.raises(ValidationError, match="archived"):
        services.update_announcement(teacher, *ids, title="Changed", text="x")
    assert Announcement.objects.get().title == "Room change"
