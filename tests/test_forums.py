"""UC-19 acceptance criteria, including denied access."""

import threading

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from helpers import make_user, url, wait_until_blocked

from audit.models import Action, Entry
from courses.models import Course, Enrolment
from courses.rules import STUDENT, TEACHER
from forums import services, views
from forums.models import Discussion, Forum, Post
from forums.rules import (
    can_delete_discussion,
    can_delete_reply,
    can_edit_post,
    check_accepts_replies,
)

DATA = {"title": "Loops", "text": "What is a **loop**?"}


@pytest.fixture
def forum(teacher, course):
    services.set_forum(teacher, course.pk, is_on=True)


@pytest.fixture
def discussion(forum, student, course):
    return services.add_discussion(student, course.pk, **DATA)


@pytest.fixture
def ids(course, discussion):
    return course.pk, discussion.pk


@pytest.fixture
def classmate(course):
    user = make_user("Nora")
    Enrolment.objects.create(user=user, course=course, role=STUDENT)
    return user


@pytest.fixture
def other_course(category):
    return Course.objects.create(category=category, code="X9", title="Other", is_visible=True)


def reply(user, ids, text="It repeats."):
    return services.add_reply(user, *ids, text=text)


def page_of(client, name, *args):
    return client.get(url(name, *args)).content.decode()


def titles(user, course):
    return [discussion.title for discussion in services.list_discussions(user, course.pk)]


def log():
    return [
        (entry.action, entry.subject_name, entry.item_name, entry.details)
        for entry in Entry.objects.order_by("subject_name")
    ]


# Rules, without a database


def test_rules():
    check_accepts_replies(False)
    with pytest.raises(ValidationError):
        check_accepts_replies(True)
    assert can_edit_post(is_author=True, is_deleted=False)
    assert not can_edit_post(is_author=True, is_deleted=True)
    assert not can_edit_post(is_author=False, is_deleted=False)
    for is_author, can_manage, expected in (
        (True, False, True), (False, True, True), (False, False, False)
    ):
        who = {"is_author": is_author, "can_manage": can_manage}
        assert can_delete_reply(**who, is_deleted=False) is expected
        assert not can_delete_reply(**who, is_deleted=True)
        assert can_delete_discussion(**who, has_replies=False) is expected
        assert can_delete_discussion(**who, has_replies=True) is can_manage


# Turning it on and off


def test_forum_starts_off_and_teacher_turns_it_on(as_user, teacher, student, course):
    address = url("forum", course.pk)
    client = as_user(student)
    assert address not in page_of(client, "course_detail", course.pk)
    assert client.get(address).status_code == 404
    client = as_user(teacher)
    assert address in page_of(client, "course_detail", course.pk)
    assert "The forum is off." in client.get(address).content.decode()
    client.get(url("forum_on", course.pk))
    assert not Forum.objects.exists()
    client.post(url("forum_on", course.pk))
    client = as_user(student)
    assert address in page_of(client, "course_detail", course.pk)
    page = client.get(address).content.decode()
    assert "There are no discussions yet." in page and "Turn the forum" not in page


def test_turning_it_off_keeps_the_discussions(as_user, teacher, student, course, ids):
    post = Post.objects.get()
    as_user(teacher).post(url("forum_off", course.pk))
    for user in (student, teacher):
        client = as_user(user)
        for name, args in (
            ("discussion_detail", ids), ("discussion_delete", ids),
            ("discussion_create", ids[:1]), ("post_edit", [*ids, post.pk]),
        ):
            assert client.get(url(name, *args)).status_code == 404
            assert client.post(url(name, *args), DATA).status_code == 404
        for change in (
            lambda user=user: services.add_discussion(user, course.pk, **DATA),
            lambda user=user: reply(user, ids),
            lambda user=user: services.delete_discussion(user, *ids),
        ):
            with pytest.raises(Http404):
                change()
    assert "Loops" not in page_of(as_user(teacher), "forum", course.pk)
    services.set_forum(teacher, course.pk, is_on=True)
    assert titles(student, course) == ["Loops"]


# Discussing


def test_students_and_teachers_discuss(as_user, teacher, student, course, forum):
    client = as_user(student)
    page = client.post(url("discussion_create", course.pk), DATA, follow=True).content.decode()
    assert "Loops" in page and "<strong>loop</strong>" in page
    discussion = Discussion.objects.get()
    address = url("discussion_detail", course.pk, discussion.pk)
    client = as_user(teacher)
    response = client.post(address, {"text": "It repeats."})
    assert response.url == f"{address}?page=1#post-{Post.objects.last().pk}"
    page = page_of(as_user(student), "discussion_detail", course.pk, discussion.pk)
    assert page.index("What is a") < page.index("It repeats.") and "Teacher</span>" in page
    page = page_of(client, "forum", course.pk)
    assert "Loops" in page and "Sam" in page and "1 reply" in page


def test_admin_takes_part(as_user, admin, student, ids):
    reply(admin, ids)
    assert "Administrator</span>" in page_of(as_user(student), "discussion_detail", *ids)


def test_a_student_with_a_teachers_name_is_not_marked(as_user, teacher, student, ids):
    type(student).objects.filter(pk=student.pk).update(name=teacher.name)
    page = page_of(as_user(teacher), "discussion_detail", *ids)
    assert "Tess" in page and "Teacher</span>" not in page


@pytest.mark.parametrize("field, value", [("title", ""), ("title", "x" * 201), ("text", " ")])
def test_title_and_text_are_required(as_user, student, course, forum, field, value):
    data = DATA | {field: value}
    response = as_user(student).post(url("discussion_create", course.pk), data)
    assert field in response.context["form"].errors and not Discussion.objects.exists()


def test_an_empty_reply_is_refused(as_user, student, ids):
    response = as_user(student).post(url("discussion_detail", *ids), {"text": " "})
    assert "text" in response.context["form"].errors and Post.objects.count() == 1


def test_text_cannot_contain_html(as_user, student, course, forum):
    bad = "<script>alert(1)</script>"
    discussion = services.add_discussion(student, course.pk, title=bad, text=bad)
    client = as_user(student)
    assert bad not in page_of(client, "forum", course.pk)
    assert bad not in page_of(client, "discussion_detail", course.pk, discussion.pk)
    assert bad not in page_of(client, "discussion_delete", course.pk, discussion.pk)


def test_order(teacher, student, course, ids):
    services.add_discussion(student, course.pk, title="Newer", text="x")
    assert titles(student, course) == ["Newer", "Loops"]
    answer = reply(teacher, ids)
    assert titles(student, course) == ["Loops", "Newer"]
    services.delete_reply(teacher, *ids, answer.pk)
    assert titles(student, course) == ["Newer", "Loops"]
    services.set_flag(teacher, *ids, "is_pinned", True)
    assert titles(student, course) == ["Loops", "Newer"]


def test_pages(as_user, monkeypatch, student, course, ids):
    monkeypatch.setattr(views, "POSTS_PER_PAGE", 2)
    monkeypatch.setattr(views, "DISCUSSIONS_PER_PAGE", 1)
    client = as_user(student)
    reply(student, ids, "Second")
    response = client.post(url("discussion_detail", *ids), {"text": "Third"})
    assert "?page=2#post-" in response.url
    page = client.get(response.url).content.decode()
    assert "Third" in page and "Second" not in page and "Page 2 of 2" in page
    services.add_discussion(student, course.pk, title="Newer", text="x")
    page = page_of(client, "forum", course.pk)
    assert "Newer" in page and "Loops" not in page and "Page 1 of 2" in page


# Own posts


def test_authors_edit_their_posts(as_user, student, ids):
    opening = Post.objects.get()
    client = as_user(student)
    page = url("post_edit", *ids, opening.pk)
    assert "What is a **loop**?" in client.get(page).content.decode()
    client.post(page, DATA)
    opening.refresh_from_db()
    assert opening.edited_at is None  # nothing changed
    shown = client.post(page, {"title": "For loops", "text": "Why?"}, follow=True)
    shown = shown.content.decode()
    assert "For loops" in shown and "Why?" in shown and "Edited" in shown
    answer = reply(student, ids)
    data = {"title": "Ignored", "text": "Changed"}
    client.post(url("post_edit", *ids, answer.pk), data)
    answer.refresh_from_db()
    assert answer.text == "Changed" and Discussion.objects.get().title == "For loops"


def test_a_deleted_reply_leaves_only_its_place(as_user, student, classmate, ids):
    answer = reply(classmate, ids, "Secret")
    client = as_user(classmate)
    page = url("reply_delete", *ids, answer.pk)
    assert "Secret" in client.get(page).content.decode()
    client.post(page)
    answer.refresh_from_db()
    assert answer.is_deleted and answer.text == ""
    page = page_of(as_user(student), "discussion_detail", *ids)
    assert "This reply was deleted." in page and "Nora" not in page
    for name in ("post_edit", "reply_delete"):
        assert as_user(classmate).get(url(name, *ids, answer.pk)).status_code == 404
    assert not Entry.objects.exists()


def test_authors_delete_a_discussion_without_replies(
    as_user, student, classmate, course, discussion, ids
):
    answer = reply(classmate, ids)
    client = as_user(student)
    address = url("discussion_delete", *ids)
    assert address not in page_of(client, "discussion_detail", *ids)
    page = client.post(address, follow=True).content.decode()
    assert "only a teacher can delete it" in page and Discussion.objects.exists()
    services.delete_reply(classmate, *ids, answer.pk)
    assert address in page_of(client, "discussion_detail", *ids)
    assert "Loops was deleted." in client.post(address, follow=True).content.decode()
    assert not Post.objects.exists() and not Entry.objects.exists()


# Moderating


def test_teacher_deletes_a_reply_which_is_logged(as_user, teacher, classmate, course, ids):
    answer = reply(classmate, ids, "Something rude")
    client = as_user(teacher)
    client.post(url("reply_delete", *ids, answer.pk))
    assert log() == [(Action.POST_DELETED, "Nora", "Loops", "")]
    page = page_of(client, "course_log", course.pk)
    assert "Forum reply deleted" in page and "nora@example.com" in page
    assert "Something rude" not in page


def test_teacher_deletes_a_discussion_which_is_logged(teacher, classmate, ids):
    for _ in range(2):
        reply(classmate, ids)
    services.delete_reply(classmate, *ids, reply(classmate, ids).pk)
    reply(teacher, ids)
    services.delete_discussion(teacher, *ids)
    assert not Discussion.objects.exists()
    assert log() == [
        (Action.DISCUSSION_DELETED, "Nora", "Loops", "2 posts by this person"),
        (Action.DISCUSSION_DELETED, "Sam", "Loops", "1 post by this person"),
    ]


def test_own_posts_of_teachers_are_not_logged(teacher, course, forum):
    discussion = services.add_discussion(teacher, course.pk, **DATA)
    answer = reply(teacher, (course.pk, discussion.pk))
    services.delete_reply(teacher, course.pk, discussion.pk, answer.pk)
    services.delete_discussion(teacher, course.pk, discussion.pk)
    assert not Entry.objects.exists()


def test_locked_discussion_accepts_no_replies(as_user, teacher, student, ids):
    client = as_user(teacher)
    client.get(url("discussion_lock", *ids))
    assert not Discussion.objects.get().is_locked
    client.post(url("discussion_lock", *ids))
    for user in (student, teacher):
        client = as_user(user)
        page = page_of(client, "discussion_detail", *ids)
        assert "This discussion is locked" in page and "Post reply" not in page
        response = client.post(url("discussion_detail", *ids), {"text": "Typed before"})
        page = response.content.decode()
        assert "it accepts no replies" in page and "Typed before" in page
    assert Post.objects.count() == 1
    client.post(url("discussion_unlock", *ids))
    reply(student, ids)


# Denied access


def test_students_change_only_their_own_posts(as_user, classmate, student, course, ids):
    opening = Post.objects.get()
    answer = reply(student, ids)
    client = as_user(classmate)
    page = page_of(client, "discussion_detail", *ids)
    for name, args in (
        ("post_edit", [*ids, opening.pk]), ("post_edit", [*ids, answer.pk]),
        ("reply_delete", [*ids, answer.pk]), ("discussion_delete", ids),
    ):
        address = url(name, *args)
        assert client.get(address).status_code == client.post(address, DATA).status_code == 403
        assert address not in page
    for name in ("pin", "unpin", "lock", "unlock"):
        address = url(f"discussion_{name}", *ids)
        assert client.post(address).status_code == 403 and address not in page
    for name in ("forum_on", "forum_off"):
        assert client.post(url(name, course.pk)).status_code == 403
    for change in (
        lambda: services.update_post(classmate, *ids, answer.pk, text="x"),
        lambda: services.delete_reply(classmate, *ids, answer.pk),
        lambda: services.delete_discussion(classmate, *ids),
        lambda: services.set_flag(student, *ids, "is_locked", True),
        lambda: services.set_forum(student, course.pk, is_on=False),
    ):
        with pytest.raises(PermissionDenied):
            change()
    assert services.is_forum_on(course) and not Discussion.objects.get().is_locked


def test_not_even_admins_edit_someone_elses_words(as_user, teacher, admin, ids):
    opening = Post.objects.get()
    for user in (teacher, admin):
        with pytest.raises(PermissionDenied):
            services.update_post(user, *ids, opening.pk, text="Changed")
        client = as_user(user)
        address = url("post_edit", *ids, opening.pk)
        assert client.post(address, DATA).status_code == 403
        assert address not in page_of(client, "discussion_detail", *ids)


@pytest.mark.parametrize("visitor", ["outsider", "other_teacher", "hidden", "unenrolled"])
def test_others_do_not_learn_that_a_discussion_exists(
    as_user, visitor, student, outsider, other_course, course, ids
):
    user = outsider
    if visitor == "other_teacher":
        Enrolment.objects.create(user=user, course=other_course, role=TEACHER)
    elif visitor == "hidden":
        user = student
        Course.objects.filter(pk=course.pk).update(is_visible=False)
    elif visitor == "unenrolled":
        user = student
        Enrolment.objects.filter(user=student).update(is_active=False)
    client = as_user(user)
    post = Post.objects.get()
    for name, args in (
        ("forum", ids[:1]), ("discussion_create", ids[:1]), ("discussion_detail", ids),
        ("discussion_delete", ids), ("post_edit", [*ids, post.pk]),
        ("reply_delete", [*ids, post.pk]),
    ):
        assert client.get(url(name, *args)).status_code == 404
        assert client.post(url(name, *args), DATA).status_code in (404, 405)
    for change in (
        lambda: services.add_discussion(user, course.pk, **DATA), lambda: reply(user, ids)
    ):
        with pytest.raises(Http404):
            change()
    assert Post.objects.count() == 1


def test_signing_in_is_needed(client, ids):
    assert client.get(url("forum", ids[0])).url.startswith(url("login"))
    assert client.post(url("discussion_detail", *ids), DATA).url.startswith(url("login"))


def test_posts_are_only_reached_through_their_own_course(teacher, other_course, course, ids):
    Enrolment.objects.create(user=teacher, course=other_course, role=TEACHER)
    services.set_forum(teacher, other_course.pk, is_on=True)
    second = services.add_discussion(teacher, course.pk, title="Second", text="x")
    opening = Post.objects.get(discussion=ids[1])
    for change in (
        lambda: reply(teacher, (other_course.pk, ids[1])),
        lambda: services.delete_discussion(teacher, other_course.pk, ids[1]),
        lambda: services.get_post(teacher, course.pk, second.pk, opening.pk),
        lambda: services.delete_reply(teacher, *ids, opening.pk),  # not a reply
    ):
        with pytest.raises(Http404):
            change()


def test_archived_course_is_read_only(as_user, teacher, student, course, ids):
    answer = reply(student, ids)
    Course.objects.update(is_archived=True)
    for user in (student, teacher):
        client = as_user(user)
        assert "Start a discussion" not in page_of(client, "forum", course.pk)
        page = page_of(client, "discussion_detail", *ids)
        assert "It repeats." in page and "nobody can reply" in page
        for text in ("Post reply", "Edit<", "Delete", "Lock"):
            assert text not in page
    for change in (
        lambda: services.add_discussion(student, course.pk, **DATA),
        lambda: reply(student, ids),
        lambda: services.update_post(student, *ids, answer.pk, text="x"),
        lambda: services.delete_reply(teacher, *ids, answer.pk),
        lambda: services.delete_discussion(teacher, *ids),
        lambda: services.set_flag(teacher, *ids, "is_locked", True),
        lambda: services.set_forum(teacher, course.pk, is_on=False),
    ):
        with pytest.raises(ValidationError, match="archived"):
            change()


def test_posts_stay_when_the_author_leaves(as_user, teacher, student, ids):
    Enrolment.objects.filter(user=student).update(is_active=False)
    page = page_of(as_user(teacher), "discussion_detail", *ids)
    assert "Sam" in page and "<strong>loop</strong>" in page


# The database


def test_database_keeps_one_opening_post(student, discussion):
    extra = {"discussion": discussion, "author": student, "created_at": "2026-01-01T00:00Z"}
    for wrong in ({"is_opening": True, "text": "x"}, {"is_deleted": True, "text": "x"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Post.objects.create(**extra, **wrong)


@pytest.mark.django_db(transaction=True)
def test_a_reply_waits_for_the_discussion_to_be_deleted(teacher, student, ids):
    """So that an author cannot delete a reply that is being posted, or the reverse."""
    refused = []

    def answer():
        try:
            reply(teacher, ids)
        except Http404 as error:
            refused.append(error)
        finally:
            connection.close()

    thread = threading.Thread(target=answer)
    with transaction.atomic():
        services.delete_discussion(student, *ids)
        thread.start()
        wait_until_blocked(thread)
    thread.join()
    assert refused and not Post.objects.exists()


def test_number_of_queries_does_not_grow(as_user, teacher, student, course, ids):
    client = as_user(student)

    def count(name, *args):
        with CaptureQueriesContext(connection) as queries:
            assert client.get(url(name, *args)).status_code == 200
        return len(queries)

    reply(teacher, ids)
    before = count("forum", course.pk), count("discussion_detail", *ids)
    for number in range(5):
        user = make_user(f"S{number}")
        Enrolment.objects.create(user=user, course=course, role=STUDENT)
        services.add_discussion(user, course.pk, **DATA)
        reply(user, ids)
    assert (count("forum", course.pk), count("discussion_detail", *ids)) == before
