"""UC-5 acceptance criteria, including denied access."""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse
from helpers import edit, url

from courses import content
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rendering import render_markdown
from courses.rules import STUDENT, TEACHER, CourseAccess, check_link, get_video_embed_url
from files.models import StoredFile

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def pdf(name="notes.pdf", contents=b"%PDF-1.7 one"):
    return SimpleUploadedFile(name, contents)


def files_on_disk(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def add(teacher, course, section):
    def add_item(type="page", value="Hello", title="Item", is_visible=True):
        return content.add_item(
            teacher,
            course.pk,
            section.pk,
            type=type,
            title=title,
            is_visible=is_visible,
            content=value,
        )

    return add_item


# Rules, without a database


@pytest.mark.parametrize(
    "role, course_visible, section_visible, item_visible, expected",
    [
        (STUDENT, True, True, True, True),
        (STUDENT, False, True, True, False),
        (STUDENT, True, False, True, False),
        (STUDENT, True, True, False, False),
        (TEACHER, False, False, False, True),
        (None, True, True, True, False),
    ],
)
def test_item_visibility_rule(role, course_visible, section_visible, item_visible, expected):
    access = CourseAccess(False, role, course_visible, False)
    assert access.can_view_item(section_visible, item_visible) is expected


YOUTUBE = "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "address, embed_url",
    [
        (VIDEO + "&t=10s", YOUTUBE),
        ("https://youtu.be/dQw4w9WgXcQ?si=abc", YOUTUBE),
        ("https://m.youtube.com/shorts/dQw4w9WgXcQ", YOUTUBE),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", YOUTUBE),
        ("https://vimeo.com/76979871", "https://player.vimeo.com/video/76979871"),
        ("https://vimeo.com/76979871/ab12", "https://player.vimeo.com/video/76979871?h=ab12"),
        (
            "https://player.vimeo.com/video/76979871?h=ab12",
            "https://player.vimeo.com/video/76979871?h=ab12",
        ),
    ],
)
def test_video_addresses(address, embed_url):
    assert get_video_embed_url(address) == embed_url


@pytest.mark.parametrize(
    "address",
    [
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/@channel",
        "https://www.youtube.com/watch?v=../../evil",
        "https://vimeo.com/about",
        "javascript:alert(1)//youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_other_addresses_cannot_be_embedded(address):
    with pytest.raises(ValidationError):
        get_video_embed_url(address)


@pytest.mark.parametrize("address", ["javascript:alert(1)", "ftp://example.com", "/profile/"])
def test_links_must_be_web_addresses(address):
    with pytest.raises(ValidationError):
        check_link(address)


def test_markdown_is_formatted_but_never_runs_scripts():
    html = render_markdown("# Title\n\n**bold** <script>x</script> [a](javascript:alert(1))")
    assert "<h2>Title</h2>" in html and "<strong>bold</strong>" in html
    assert "<script" not in html and "href" not in html


# Building content


def test_teacher_builds_a_course(as_user, teacher, course):
    client = as_user(teacher)
    client.post(url("section_create", course.pk), {"title": "Week 1", "is_visible": "on"})
    section = Section.objects.get()
    for type, value in (
        ("page", "**Welcome**"),
        ("link", "https://example.com/"),
        ("video", VIDEO),
        ("file", pdf()),
    ):
        response = client.post(
            url("item_create", course.pk, section.pk, type),
            {"title": f"My {type}", "is_visible": "on", "content": value},
        )
        assert response.status_code == 302
    items = list(CourseItem.objects.order_by("position"))
    assert [item.type for item in items] == ["page", "link", "video", "file"]

    course_page = client.get(url("course_detail", course.pk)).content.decode()
    assert all(item.title in course_page for item in items)
    pages = [client.get(url("item_detail", course.pk, i.pk)).content.decode() for i in items]
    assert "<strong>Welcome</strong>" in pages[0]
    assert "https://example.com/" in pages[1]
    assert f'src="{YOUTUBE}"' in pages[2]
    assert "notes.pdf" in pages[3]


def test_forms_start_visible_and_unticking_hides(as_user, teacher, course, section):
    page = url("item_create", course.pk, section.pk, "page")
    assert as_user(teacher).get(page).context["form"]["is_visible"].value() is True
    as_user(teacher).post(page, {"title": "Draft", "content": "x"})
    assert CourseItem.objects.get().is_visible is False


@pytest.mark.parametrize(
    "type, value, message",
    [
        ("link", "javascript:alert(1)", "valid URL"),
        ("link", "ftp://example.com/", "http://"),
        ("video", "https://example.com/", "YouTube or Vimeo"),
        ("file", pdf("page.html", b"<html>"), "not allowed"),
        ("file", pdf("fake.pdf", b"<html>"), "do not look like"),
    ],
)
def test_refused_content_is_explained_and_not_saved(
    as_user, teacher, course, section, upload_folder, type, value, message
):
    response = as_user(teacher).post(
        url("item_create", course.pk, section.pk, type), {"title": "Bad", "content": value}
    )
    assert message in str(response.context["form"].errors["content"])
    assert not CourseItem.objects.exists() and not files_on_disk(upload_folder)


def test_unknown_item_type(as_user, teacher, course, section):
    page = url("item_create", course.pk, section.pk, "forum")
    assert as_user(teacher).get(page).status_code == 404


def test_edit_and_move_to_another_section(as_user, teacher, course, section, add):
    item = add(title="Old")
    other = content.add_section(teacher, course.pk, title="Week 2", is_visible=True)
    page = url("item_edit", course.pk, item.pk)
    assert "Hello" in as_user(teacher).get(page).content.decode()
    edit(as_user(teacher), page, {"title": "New", "content": "Bye", "section": other.pk})
    item.refresh_from_db()
    assert (item.title, item.text, item.section, item.is_visible) == ("New", "Bye", other, False)


def test_rename_and_hide_a_section(as_user, teacher, course, section):
    edit(as_user(teacher), url("section_edit", course.pk, section.pk), {"title": "Intro"})
    section.refresh_from_db()
    assert (section.title, section.is_visible) == ("Intro", False)


def test_reordering(as_user, teacher, course, section, add):
    for title in "ABC":
        add(title=title)
    content.add_section(teacher, course.pk, title="Week 2", is_visible=True)

    def press(name, title, model):
        as_user(teacher).post(url(name, course.pk, model.objects.get(title=title).pk))
        return "".join(model.objects.order_by("position").values_list("title", flat=True))

    assert press("item_move_up", "C", CourseItem) == "ACB"
    assert press("item_move_down", "A", CourseItem) == "CAB"
    assert press("item_move_up", "C", CourseItem) == "CAB"  # already first
    assert press("item_move_down", "B", CourseItem) == "CAB"  # already last
    assert press("section_move_down", "Week 1", Section) == "Week 2Week 1"


def test_only_empty_sections_can_be_deleted(as_user, teacher, course, section, add):
    item = add()
    response = as_user(teacher).post(url("section_delete", course.pk, section.pk), follow=True)
    assert "Only an empty section" in response.content.decode()
    content.delete_item(teacher, course.pk, item.pk)
    as_user(teacher).post(url("section_delete", course.pk, section.pk))
    assert not Section.objects.exists()


def test_deleting_an_item_asks_first(as_user, teacher, course, add):
    page = url("item_delete", course.pk, add().pk)
    assert "cannot be undone" in as_user(teacher).get(page).content.decode()
    assert CourseItem.objects.exists()
    as_user(teacher).post(page)
    assert not CourseItem.objects.exists()


# Files


def test_replacing_and_deleting_a_file_removes_the_old_one(
    as_user, teacher, course, section, add, upload_folder, django_capture_on_commit_callbacks
):
    item = add("file", pdf())
    page = url("item_edit", course.pk, item.pk)
    data = {"title": "Notes", "section": section.pk}

    edit(as_user(teacher), page, data)  # no new file: the present one is kept
    item.refresh_from_db()
    assert item.file.original_name == "notes.pdf"

    with django_capture_on_commit_callbacks(execute=True):
        edit(as_user(teacher), page, {**data, "content": pdf("new.pdf", b"%PDF-1.7 two")})
    item.refresh_from_db()
    assert item.file.original_name == "new.pdf" and StoredFile.objects.count() == 1
    assert [path.read_bytes() for path in files_on_disk(upload_folder)] == [b"%PDF-1.7 two"]

    with django_capture_on_commit_callbacks(execute=True):
        content.delete_item(teacher, course.pk, item.pk)
    assert not StoredFile.objects.exists() and not files_on_disk(upload_folder)


def test_refused_replacement_keeps_the_old_file(
    as_user, teacher, course, section, add, upload_folder
):
    item = add("file", pdf())
    data = {"title": "Notes", "section": section.pk, "content": pdf("x.html", b"<html>")}
    response = edit(as_user(teacher), url("item_edit", course.pk, item.pk), data)
    assert "content" in response.context["form"].errors
    item.refresh_from_db()
    assert item.file.original_name == "notes.pdf" and len(files_on_disk(upload_folder)) == 1


def test_download_headers(as_user, student, course, add):
    response = as_user(student).get(url("item_download", course.pk, add("file", pdf()).pk))
    assert b"".join(response.streaming_content) == b"%PDF-1.7 one"
    assert response["Content-Disposition"].startswith("attachment")
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in response["Cache-Control"]


def test_only_files_can_be_downloaded(as_user, student, course, add):
    page = url("item_download", course.pk, add().pk)
    assert as_user(student).get(page).status_code == 404


# Who sees what


@pytest.mark.parametrize("hidden", ["course", "section", "item"])
def test_hidden_content_is_not_found_even_by_direct_link(
    as_user, admin, teacher, student, outsider, course, section, add, hidden
):
    item = add("file", pdf())
    pages = [url(name, course.pk, item.pk) for name in ("item_detail", "item_download")]

    def statuses(user):
        return [as_user(user).get(page).status_code for page in pages]

    assert statuses(student) == [200, 200] and statuses(outsider) == [404, 404]
    target = {"course": course, "section": section, "item": item}[hidden]
    type(target).objects.filter(pk=target.pk).update(is_visible=False)
    assert statuses(student) == [404, 404]
    assert statuses(teacher) == statuses(admin) == [200, 200]


def test_course_page_leaves_out_hidden_content(as_user, teacher, student, course, add):
    add(title="Shown item")
    add(title="Secret item", is_visible=False)
    content.add_section(teacher, course.pk, title="Secret week", is_visible=False)

    def page(user):
        return as_user(user).get(url("course_detail", course.pk)).content.decode()

    assert "Shown item" in page(student) and "Secret" not in page(student)
    assert "Secret item" in page(teacher) and "Secret week" in page(teacher)
    assert "Add section" in page(teacher) and "Add section" not in page(student)


def test_unenrolled_student_cannot_download(as_user, student, course, add):
    page = url("item_download", course.pk, add("file", pdf()).pk)
    Enrolment.objects.filter(user=student).update(is_active=False)
    assert as_user(student).get(page).status_code == 404


def test_archived_content_is_readable_but_cannot_be_changed(
    as_user, admin, teacher, student, course, section, add
):
    item = add("file", pdf())
    Course.objects.update(is_archived=True)
    for user in (admin, teacher, student):
        page = url("item_download", course.pk, item.pk)
        assert as_user(user).get(page).status_code == 200
    new = {"title": "X", "is_visible": True}
    for user in (admin, teacher):
        for action in (
            lambda: content.add_section(user, course.pk, **new),
            lambda: content.update_section(user, course.pk, section.pk, **new),
            lambda: content.move_section(user, course.pk, section.pk, content.UP),
            lambda: content.delete_section(user, course.pk, section.pk),
            lambda: add(),
            lambda: content.update_item(
                user, course.pk, item.pk, section_id=section.pk, content=None, **new
            ),
            lambda: content.move_item(user, course.pk, item.pk, content.UP),
            lambda: content.delete_item(user, course.pk, item.pk),
        ):
            with pytest.raises(ValidationError, match="archived"):
                action()
        for page in ("item_edit", "item_delete"):
            shown = as_user(user).get(url(page, course.pk, item.pk)).content.decode()
            assert "archived" in shown and "<button class=\"btn btn-primary\">Save" not in shown


def test_content_cannot_be_reached_or_moved_through_another_course(
    teacher, category, course, section, add
):
    item = add()
    other = Course.objects.create(category=category, code="MA1", title="Algebra")
    Enrolment.objects.create(user=teacher, course=other, role=TEACHER)
    foreign = content.add_section(teacher, other.pk, title="Foreign", is_visible=True)
    new = {"title": "X", "is_visible": True}
    for action in (
        lambda: content.get_item(teacher, other.pk, item.pk),
        lambda: content.delete_item(teacher, other.pk, item.pk),
        lambda: content.update_section(teacher, other.pk, section.pk, **new),
        lambda: content.update_item(
            teacher, course.pk, item.pk, section_id=foreign.pk, content="x", **new
        ),
    ):
        with pytest.raises(Http404):
            action()


def test_database_refuses_a_file_item_without_a_file(section):
    with pytest.raises(IntegrityError), transaction.atomic():
        CourseItem.objects.create(section=section, type="file", title="X", position=0)


# Denied access

SECTION, ITEM = "section", "item"
PAGES = [
    ("get", "section_create", None),
    ("post", "section_create", None),
    ("get", "section_edit", SECTION),
    ("post", "section_edit", SECTION),
    ("post", "section_move_up", SECTION),
    ("post", "section_move_down", SECTION),
    ("post", "section_delete", SECTION),
    ("get", "item_create", "type"),
    ("post", "item_create", "type"),
    ("get", "item_edit", ITEM),
    ("post", "item_edit", ITEM),
    ("post", "item_move_up", ITEM),
    ("post", "item_move_down", ITEM),
    ("get", "item_delete", ITEM),
    ("post", "item_delete", ITEM),
]


@pytest.mark.parametrize("method, name, target", PAGES)
def test_only_managers_change_content(
    client, student, outsider, course, section, add, method, name, target
):
    item = add()
    add(title="Second")
    args = {None: [], SECTION: [section.pk], ITEM: [item.pk], "type": [section.pk, "page"]}
    page = url(name, course.pk, *args[target])
    data = {"title": "Hacked", "content": "Hacked", "section": section.pk}

    def state():
        return [list(model.objects.order_by("pk").values()) for model in (Section, CourseItem)]

    before = state()
    response = getattr(client, method)(page, data)
    assert response.status_code == 302 and response.url.startswith(reverse("login"))
    for user, status in ((student, 403), (outsider, 404)):
        client.force_login(user)
        assert getattr(client, method)(page, data).status_code == status
    assert state() == before


@pytest.mark.parametrize("name", ["item_detail", "item_download"])
def test_reading_requires_sign_in(client, course, add, name):
    response = client.get(url(name, course.pk, add("file", pdf()).pk))
    assert response.url.startswith(reverse("login"))


def test_services_refuse_students(student, course, section):
    with pytest.raises(PermissionDenied):
        content.add_section(student, course.pk, title="X", is_visible=True)
    with pytest.raises(PermissionDenied):
        content.get_section(student, course.pk, section.pk)
