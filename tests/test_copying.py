"""UC-21 acceptance criteria, including who may not copy a course."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import Http404
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from helpers import url

from announcements import services as announcement_services
from assignments import services as assignment_services
from assignments.models import Assignment, Submission
from audit.models import Action, Entry
from completion.models import Tick
from courses import content, copying, hooks
from courses.copying import copy_course
from courses.models import Course, CourseItem, Enrolment
from courses.rules import move_due_date
from files.models import StoredFile
from forums.models import Forum, Post
from grading import services as grading_services
from grading.models import CategorisedItem, Grade, GradeCategory
from quizzes import services as quiz_services
from quizzes.models import Attempt, Quiz

DUE = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)


def pdf(contents=b"%PDF-1.7 one"):
    return SimpleUploadedFile("notes.pdf", contents)


@pytest.fixture
def full(teacher, student, course):
    """The course with every kind of content, and with work of a student."""
    week_1 = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    week_2 = content.add_section(teacher, course.pk, title="Week 2", is_visible=False)
    content.move_section(teacher, course.pk, week_2.pk, content.UP)
    for type, value in {
        "page": "Some **text**",
        "file": pdf(),
        "link": "https://example.com/a",
        "video": "https://youtu.be/dQw4w9WgXcQ",
    }.items():
        item = content.add_item(
            teacher, course.pk, week_1.pk, type=type, title=f"A {type}",
            is_visible=type != "link", content=value,
        )
    content.move_item(teacher, course.pk, item.pk, content.UP)
    essay = assignment_services.add_assignment(
        teacher, course.pk, section_id=week_1.pk, title="Essay", is_visible=True,
        instructions="Write", due_at=DUE, max_points=20, accepts_late=True,
    ).item
    quiz = quiz_services.add_quiz(
        teacher, course.pk, section_id=week_2.pk, title="Quiz", is_visible=True,
        instructions="Think", due_at=DUE + timedelta(days=1), max_attempts=3,
    ).item
    for type, options in {
        "choice": [("One", True), ("Two", False)],
        "true-false": [("True", False), ("False", True)],
        "short": [("Yes", True), ("Yeah", True)],
    }.items():
        quiz_services.add_question(
            teacher, course.pk, quiz.pk, type=type, text=f"A {type}", points=2, options=options
        )
    exams = GradeCategory.objects.create(course=course, name="Exams", weight=60)
    GradeCategory.objects.create(course=course, name="Homework", weight=40)
    CategorisedItem.objects.create(item=quiz, category=exams)

    sam = Enrolment.objects.get(user=student)
    now = timezone.now()
    Submission.objects.create(
        assignment=essay.assignment, enrolment=sam, text="Mine", submitted_at=now
    )
    Grade.objects.create(
        assignment=essay.assignment, enrolment=sam, points=Decimal(9), grader=teacher,
        feedback="Private", graded_at=now, released_at=now,
    )
    Attempt.objects.create(quiz=quiz.quiz, enrolment=sam, submitted_at=now, points=2)
    Tick.objects.create(enrolment=sam, item=CourseItem.objects.get(title="A page"))
    announcement_services.add_announcement(teacher, course.pk, title="News", text="Hi")
    Course.objects.filter(pk=course.pk).update(join_code="ABCDEFGH23")
    course.refresh_from_db()
    return course


def copy(actor, course, days=364, code="CS102", **changes):
    details = {"category": course.category, "title": "Next year", "description": "New"}
    return copy_course(actor, course.pk, days=days, code=code, **details | changes).target


def describe(course, days=0):
    """Everything that a copy must share, with due dates moved by `days`."""
    result = []
    categories = dict(CategorisedItem.objects.values_list("item_id", "category__name"))
    for section in course.sections.order_by("position"):
        items = []
        for item in section.items.order_by("position"):
            about = [item.type, item.title, item.position, item.is_visible, item.text, item.url]
            about.append(categories.get(item.pk))
            if item.file:
                with item.file.file.open("rb") as contents:
                    about += [
                        item.file.original_name, item.file.content_type, item.file.size,
                        contents.read(),
                    ]
            if item.type == "assignment":
                row = item.assignment
                about += [row.instructions, row.max_points, row.accepts_late]
                about.append(row.due_at + timedelta(days=days))
            if item.type == "quiz":
                about += [item.quiz.instructions, item.quiz.max_attempts]
                about.append(item.quiz.due_at + timedelta(days=days))
                about += [
                    (q.type, q.text, q.points, q.position,
                     list(q.options.values_list("text", "is_correct", "position")))
                    for q in item.quiz.questions.order_by("position")
                ]
            items.append(about)
        result.append((section.title, section.position, section.is_visible, items))
    weights = list(course.grade_categories.order_by("pk").values_list("name", "weight"))
    return result, weights


def files_on_disk(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


# What is copied


def test_content_is_copied_with_moved_dates(admin, full):
    before = describe(full)
    new = copy(admin, full)
    assert describe(new) == describe(full, days=364)
    assert describe(full) == before
    assert [title for title, *_ in describe(new)[0]] == ["Week 2", "Week 1"]
    assert Assignment.objects.get(item__section__course=new).due_at == DUE + timedelta(days=364)
    assert describe(copy(admin, full, days=-7, code="CS103")) == describe(full, days=-7)


def test_the_copy_starts_hidden_with_its_own_details(admin, full):
    new = copy(admin, full)
    new.refresh_from_db()
    assert (new.code, new.title, new.description) == ("CS102", "Next year", "New")
    assert not new.is_visible and not new.is_archived and new.join_code is None


def test_nothing_about_people_is_copied(admin, student, full):
    Forum.objects.create(course=full, is_on=True)
    models = [Enrolment, Submission, Grade, Attempt, Tick, Post, Forum]
    before = [model.objects.count() for model in models]
    new = copy(admin, full)
    assert [model.objects.count() for model in models] == before
    assert not new.enrolments.exists() and not new.announcements.exists()


def test_an_archived_course_can_be_copied(admin, full):
    Course.objects.filter(pk=full.pk).update(is_archived=True, archived_at=timezone.now())
    new = copy(admin, full)
    assert not new.is_archived and new.archived_at is None
    assert describe(new) == describe(full, days=364)


def test_an_empty_course_can_be_copied(admin, course):
    assert describe(copy(admin, course)) == ([], [])


def test_changing_one_course_leaves_the_other_alone(admin, full, django_capture_on_commit_callbacks):
    new = copy(admin, full)
    before = describe(full)
    item = CourseItem.objects.get(section__course=new, type="file")
    with django_capture_on_commit_callbacks(execute=True):
        content.update_item(
            admin, new.pk, item.pk, section_id=item.section_id, title="Changed",
            is_visible=True, content=pdf(b"%PDF-1.7 two"),
        )
        quiz = Quiz.objects.get(item__section__course=new)
        quiz_services.delete_question(
            admin, new.pk, quiz.item_id, quiz.questions.order_by("position").first().pk
        )
    assert describe(full) == before


def test_questions_can_be_changed_in_the_copy(admin, full):
    """The original has attempts, which fix its questions. The copy has none."""
    new = copy(admin, full)
    quiz = Quiz.objects.get(item__section__course=new)
    quiz_services.add_question(
        admin, new.pk, quiz.item_id, type="short", text="More", points=1, options=[("A", True)]
    )
    assert quiz.questions.count() == 4


def test_due_dates_keep_their_time_when_the_clocks_change():
    with timezone.override("Europe/Berlin"):
        due_at = timezone.localtime(datetime(2027, 3, 1, 8, 0, tzinfo=UTC))
        moved = move_due_date(due_at, 60)
    assert (due_at.hour, moved.hour) == (9, 9)
    assert moved.astimezone(UTC) == datetime(2027, 4, 30, 7, 0, tzinfo=UTC)


def test_larger_courses_need_no_more_queries(admin, teacher, full):
    def count(code):
        with CaptureQueriesContext(connection) as queries:
            copy(admin, full, code=code)
        return len(queries)

    assert full.category  # loaded now, so that it is not counted
    few = count("A1")
    section = full.sections.first()
    for number in range(5):
        content.add_item(
            teacher, full.pk, section.pk, type="page", title=f"{number}", is_visible=True,
            content="x",
        )
        assignment_services.add_assignment(
            teacher, full.pk, section_id=section.pk, title=f"{number}", is_visible=True,
            instructions="", due_at=DUE, max_points=5, accepts_late=False,
        )
    assert count("A2") == few


# Failures


def fail(copy):
    raise RuntimeError


def test_a_failure_leaves_nothing_behind(admin, full, upload_folder):
    hooks.course_copied.append(fail)
    try:
        before = files_on_disk(upload_folder)
        with pytest.raises(RuntimeError):
            copy(admin, full)
    finally:
        hooks.course_copied.remove(fail)
    assert files_on_disk(upload_folder) == before and len(before) == 1
    assert Course.objects.count() == StoredFile.objects.count() == 1
    assert not Entry.objects.filter(action=Action.COURSE_COPIED).exists()


def test_a_missing_file_is_named(admin, as_user, full):
    file = StoredFile.objects.get()
    file.file.storage.delete(file.file.name)
    response = as_user(admin).post(url("course_copy", full.pk), form_data(full))
    assert "the file of “A file” is missing" in response.content.decode()
    assert Course.objects.count() == 1


def test_an_archived_course_is_copied_without_missing_files(admin, as_user, full, upload_folder):
    Course.objects.filter(pk=full.pk).update(is_archived=True)
    file = StoredFile.objects.get()
    file.file.storage.delete(file.file.name)
    response = as_user(admin).post(url("course_copy", full.pk), form_data(full), follow=True)
    assert "Left out, because the file is missing: “A file”." in response.content.decode()
    titles = CourseItem.objects.filter(section__course__code="CS102").values_list("title", flat=True)
    assert sorted(titles) == ["A link", "A page", "A video", "Essay", "Quiz"]
    assert StoredFile.objects.count() == 1 and not files_on_disk(upload_folder)


def test_files_are_copied_before_anything_is_locked(admin, full):
    with CaptureQueriesContext(connection) as queries:
        copy(admin, full)
    statements = [query["sql"] for query in queries]
    stored = [n for n, sql in enumerate(statements) if "INSERT INTO \"files_storedfile\"" in sql]
    locked = [n for n, sql in enumerate(statements) if "FOR UPDATE" in sql]
    assert len(stored) == 1 and len(locked) == 2 and stored[0] < locked[0]


def test_files_that_change_during_the_copy(
    admin, teacher, full, upload_folder, monkeypatch, django_capture_on_commit_callbacks
):
    """One is replaced, one deleted and one added before the course is locked."""
    section = full.sections.get(title="Week 1")

    def add(title, contents):
        return content.add_item(
            teacher, full.pk, section.pk, type="file", title=title, is_visible=True,
            content=pdf(contents),
        )

    replaced, deleted = CourseItem.objects.get(title="A file"), add("Deleted", b"%PDF-1.7 old")
    copy_files = copying._copy_files

    def change_meanwhile(*args):
        files = copy_files(*args)
        content.update_item(
            teacher, full.pk, replaced.pk, section_id=section.pk, title="A file",
            is_visible=True, content=pdf(b"%PDF-1.7 new"),
        )
        content.delete_item(teacher, full.pk, deleted.pk)
        add("Added", b"%PDF-1.7 added")
        return files

    monkeypatch.setattr(copying, "_copy_files", change_meanwhile)
    with django_capture_on_commit_callbacks(execute=True):
        new = copy(admin, full)
    assert describe(new) == describe(full, days=364)
    assert new.sections.get(title="Week 1").items.filter(title="Added").exists()
    assert StoredFile.objects.count() == len(files_on_disk(upload_folder)) == 4


@pytest.mark.parametrize("days", [30000, -30000, 10**9])
def test_dates_stay_in_range(admin, full, days):
    with pytest.raises(ValidationError) as error:
        copy(admin, full, days=days)
    assert "days" in error.value.message_dict and Course.objects.count() == 1


# The page


def form_data(course, **changes):
    return {
        "category": course.category_id, "code": "CS102", "title": "Next year",
        "description": "", "days": "364",
    } | changes


def test_an_admin_copies_a_course_on_the_page(admin, as_user, full):
    client = as_user(admin)
    address = url("course_copy", full.pk)
    assert address in client.get(url("course_detail", full.pk)).content.decode()
    page = client.get(address).content.decode()
    assert 'value="Programming"' in page and 'value="CS101"' not in page
    response = client.post(address, form_data(full), follow=True)
    new = Course.objects.get(code="CS102")
    assert response.redirect_chain[-1][0] == url("course_detail", new.pk)
    page = response.content.decode()
    assert "Programming was copied. Students cannot see the copy yet." in page
    assert "Week 1" in page and "Essay" in page


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"code": "cs101"}, "Another course already has this code."),
        ({"days": ""}, "This field is required."),
        ({"days": "3651"}, "less than or equal to 3650"),
        ({"days": "1.5"}, "Enter a whole number."),
    ],
)
def test_mistakes_copy_nothing(admin, as_user, full, upload_folder, changes, message):
    response = as_user(admin).post(url("course_copy", full.pk), form_data(full, **changes))
    assert message in response.content.decode()
    assert Course.objects.count() == 1 and len(files_on_disk(upload_folder)) == 1


def test_the_copy_is_logged(admin, full):
    new = copy(admin, full, days=-7)
    entry = Entry.objects.get(action=Action.COURSE_COPIED)
    assert (entry.actor, entry.course_id, entry.course_name) == (admin, new.pk, "CS102 Next year")
    assert (entry.old, entry.new) == ("CS101 Programming", "CS102 Next year")
    assert entry.details == "Due dates moved 7 days back"


def test_teachers_do_not_see_where_a_copy_came_from(admin, outsider, as_user, full):
    new = copy(admin, full)
    Enrolment.objects.create(user=outsider, course=new, role="teacher")
    page = as_user(outsider).get(url("course_log", new.pk)).content.decode()
    assert "moved 364 days forward" in page and "CS101" not in page
    for address in (url("course_log", new.pk), url("full_log")):
        assert "CS101 Programming" in as_user(admin).get(address).content.decode()


# Denied access


@pytest.mark.parametrize("who", ["teacher", "student", "outsider"])
def test_only_admins_copy_courses(who, request, as_user, full):
    user = request.getfixturevalue(who)
    client, address = as_user(user), url("course_copy", full.pk)
    assert client.get(address).status_code == 403
    assert client.post(address, form_data(full)).status_code == 403
    with pytest.raises(PermissionDenied):
        copy(user, full)
    assert address not in client.get(url("course_detail", full.pk)).content.decode()
    assert Course.objects.count() == 1


def test_visitors_and_unknown_courses(client, admin, as_user, full):
    address = url("course_copy", full.pk)
    assert client.post(address, form_data(full)).url.startswith(url("login"))
    assert as_user(admin).get(url("course_copy", 0)).status_code == 404
    with pytest.raises(Http404):
        copy_course(admin, 0, days=0, category=full.category, code="X", title="X", description="")
    assert Course.objects.count() == 1
