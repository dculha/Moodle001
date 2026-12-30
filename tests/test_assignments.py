"""UC-6 and UC-7 acceptance criteria, including denied access."""

import threading
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from helpers import edit, make_user, url

from assignments import hooks, services
from assignments.models import Assignment, Submission
from assignments.rules import check_can_submit, get_status
from courses import content
from courses import services as course_services
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rules import STUDENT, TEACHER
from files.models import StoredFile

NOW = timezone.now()
HOUR = timedelta(hours=1)
LATE_WARNED = 'name="late_warned"'


def pdf(name="work.pdf", contents=b"%PDF-1.7 work"):
    return SimpleUploadedFile(name, contents)


def files_on_disk(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def assignment(teacher, course, section):
    return services.add_assignment(
        teacher,
        course.pk,
        section_id=section.pk,
        title="Essay",
        is_visible=True,
        instructions="Write **clearly**",
        due_at=NOW + HOUR,
        max_points=20,
        accepts_late=False,
    )


@pytest.fixture
def ids(course, assignment):
    return course.pk, assignment.item_id


def pass_due_date(accepts_late):
    Assignment.objects.update(due_at=NOW - HOUR, accepts_late=accepts_late)


def form_data(**changes):
    return {
        "title": "Essay",
        "instructions": "Write",
        "due_at": "2030-06-01T12:00",
        "max_points": "20",
        "is_visible": "on",
        **changes,
    }


# Rules, without a database


@pytest.mark.parametrize(
    "now, accepts_late, is_graded, allowed",
    [
        (NOW, False, False, True),  # exactly on the due date
        (NOW + HOUR, False, False, False),
        (NOW + HOUR, True, False, True),
        (NOW - HOUR, True, True, False),
    ],
)
def test_submission_rule(now, accepts_late, is_graded, allowed):
    def check():
        check_can_submit(now=now, due_at=NOW, accepts_late=accepts_late, is_graded=is_graded)

    if allowed:
        check()
    else:
        with pytest.raises(ValidationError):
            check()


def test_status_rule():
    assert get_status(None, NOW, NOW - HOUR) == "Not submitted yet"
    assert get_status(None, NOW, NOW + HOUR) == "Missing"
    assert get_status(NOW, NOW, NOW + HOUR) == "Submitted"
    assert get_status(NOW + HOUR, NOW, NOW + HOUR) == "Late"


# UC-6: assignments


def test_teacher_creates_an_assignment_from_the_course_page(as_user, teacher, course, section):
    client = as_user(teacher)
    button = url("item_create", course.pk, section.pk, "assignment")
    assert button in client.get(url("course_detail", course.pk)).content.decode()
    page = client.get(button).url
    client.post(page, form_data(accepts_late="on"))
    assignment = Assignment.objects.get()
    assert (assignment.item.title, assignment.item.section) == ("Essay", section)
    assert (assignment.max_points, assignment.accepts_late) == (20, True)
    # Entered as Istanbul time (UTC+3).
    assert assignment.due_at.isoformat() == "2030-06-01T09:00:00+00:00"


@pytest.mark.parametrize(
    "field, value",
    [("due_at", ""), ("max_points", "0"), ("max_points", ""), ("title", "")]
    + [("due_at", f"{year}-01-01T00:00") for year in ("0001", "0203", "1999", "2100", "9999")],
)
def test_required_details(as_user, teacher, course, section, field, value):
    page = url("assignment_create", course.pk, section.pk)
    response = as_user(teacher).post(page, form_data(**{field: value}))
    assert field in response.context["form"].errors
    assert not CourseItem.objects.exists()


def test_teacher_edits_an_assignment(as_user, teacher, course, assignment, ids):
    client = as_user(teacher)
    page = client.get(url("item_edit", *ids)).url
    shown = client.get(page).content.decode()
    assert timezone.localtime(assignment.due_at).strftime("%Y-%m-%dT%H:%M") in shown
    other = content.add_section(teacher, course.pk, title="Week 2", is_visible=True)
    edit(client, page, form_data(title="Report", max_points="50", section=other.pk))
    assignment = Assignment.objects.get()
    assert (assignment.item.title, assignment.item.section) == ("Report", other)
    assert assignment.max_points == 50


def test_course_page_link_leads_to_the_assignment(as_user, student, ids):
    response = as_user(student).get(url("item_detail", *ids), follow=True)
    page = response.content.decode()
    assert "<strong>clearly</strong>" in page and "Submit your work" in page


def test_assignment_without_work_can_be_deleted(teacher, assignment, ids):
    content.delete_item(teacher, *ids)
    assert not Assignment.objects.exists() and not CourseItem.objects.exists()


def test_assignment_with_work_cannot_be_deleted(as_user, teacher, student, ids):
    services.submit(student, *ids, text="Done")
    response = as_user(teacher).post(url("item_delete", *ids), follow=True)
    assert "cannot be deleted" in response.content.decode()
    assert Submission.objects.exists()


# UC-7: submitting


def test_student_submits_text_and_a_file(as_user, student, ids):
    client = as_user(student)
    response = client.post(url("submit", *ids), {"text": "My essay", "file": pdf()}, follow=True)
    page = response.content.decode()
    assert "Your work was submitted." in page and "work.pdf" in page and "My essay" in page
    submission = Submission.objects.get()
    assert submission.enrolment.user == student and not submission.is_late
    assert timezone.now() - submission.submitted_at < timedelta(minutes=1)


def test_empty_submission_is_refused(as_user, student, ids):
    response = as_user(student).post(url("submit", *ids), {"text": "  "})
    assert "Enter some text or choose a file" in response.content.decode()
    assert not Submission.objects.exists()


def test_refused_file_type(as_user, student, ids, upload_folder):
    bad = pdf("page.html", b"<html>")
    response = as_user(student).post(url("submit", *ids), {"text": "x", "file": bad})
    assert "not allowed" in str(response.context["form"].errors["file"])
    assert not Submission.objects.exists() and not files_on_disk(upload_folder)


def test_replacing_work(
    as_user, student, ids, upload_folder, django_capture_on_commit_callbacks
):
    def submit(**data):
        with django_capture_on_commit_callbacks(execute=True):
            as_user(student).post(url("submit", *ids), data)
        submission = Submission.objects.get()  # still only one
        name = submission.file.original_name if submission.file else None
        assert len(files_on_disk(upload_folder)) == StoredFile.objects.count() == bool(name)
        return submission.text, name

    assert submit(text="One", file=pdf("one.pdf")) == ("One", "one.pdf")
    assert submit(text="Two") == ("Two", "one.pdf")  # the file is kept
    assert submit(text="Two", file=pdf("two.pdf")) == ("Two", "two.pdf")
    assert submit(text="", remove_file="on") == ("Two", "two.pdf")  # nothing would be left
    assert submit(text="Three", remove_file="on") == ("Three", None)


def test_late_work_is_refused_unless_accepted(as_user, student, ids, upload_folder):
    pass_due_date(accepts_late=False)
    client = as_user(student)
    response = client.post(url("submit", *ids), {"text": "x", "file": pdf()}, follow=True)
    assert "late work is not accepted" in response.content.decode()
    assert not Submission.objects.exists() and not files_on_disk(upload_folder)

    Assignment.objects.update(accepts_late=True)
    assert "will be marked as late" in client.get(url("submit", *ids)).content.decode()
    response = client.post(url("submit", *ids), {"text": "x", "late_warned": "on"}, follow=True)
    assert "It is marked as late." in response.content.decode()
    assert Submission.objects.get().is_late


def test_replacing_on_time_work_late_warns_first(as_user, student, ids):
    services.submit(student, *ids, text="On time")
    Submission.objects.update(submitted_at=NOW - 2 * HOUR)
    pass_due_date(accepts_late=True)
    page = as_user(student).get(url("submit", *ids)).content.decode()
    assert "If you replace it, it counts as late" in page
    services.submit(student, *ids, text="Replaced", late_warned=True)
    assert Submission.objects.get().is_late


@pytest.mark.parametrize("has_earlier_work", [True, False])
def test_due_date_passing_while_the_form_is_open(
    as_user, student, ids, upload_folder, has_earlier_work
):
    if has_earlier_work:
        services.submit(student, *ids, text="On time")
        Submission.objects.update(submitted_at=NOW - 2 * HOUR)
    client = as_user(student)
    assert LATE_WARNED not in client.get(url("submit", *ids)).content.decode()
    pass_due_date(accepts_late=True)

    response = client.post(url("submit", *ids), {"text": "Typed text", "file": pdf()})
    page = response.content.decode()
    assert "Nothing was saved yet" in page and "will be marked as late" in page
    assert "Typed text" in page and LATE_WARNED in page
    texts = list(Submission.objects.values_list("text", flat=True))
    assert texts == (["On time"] if has_earlier_work else [])
    assert not files_on_disk(upload_folder)

    client.post(url("submit", *ids), {"text": "Typed text", "late_warned": "on"})
    submission = Submission.objects.get()
    assert submission.text == "Typed text" and submission.is_late


def test_file_name_is_shown_as_plain_text(as_user, teacher, student, ids):
    work = services.submit(student, *ids, text="x", file=pdf("<img src=x onerror=alert(1)>.pdf"))
    pages = [
        (student, url("submit", *ids)),
        (student, url("assignment_detail", *ids)),
        (teacher, url("submission_detail", *ids, work.pk)),
    ]
    for user, address in pages:
        page = as_user(user).get(address).content.decode()
        assert "&lt;img src=x" in page and "<img src=x" not in page


def test_extending_the_due_date_clears_late(student, ids):
    pass_due_date(accepts_late=True)
    assert services.submit(student, *ids, text="x", late_warned=True).is_late
    Assignment.objects.update(due_at=NOW + HOUR)
    assert not Submission.objects.get().is_late


def test_graded_work_is_locked(as_user, student, ids, monkeypatch):
    services.submit(student, *ids, text="First")
    monkeypatch.setattr(hooks.is_graded, "_checks", [lambda assignment, enrolment: True])
    response = as_user(student).post(url("submit", *ids), {"text": "Second"}, follow=True)
    assert "has been graded" in response.content.decode()
    assert Submission.objects.get().text == "First"


def test_archived_course_accepts_no_work(as_user, student, ids):
    services.submit(student, *ids, text="First")
    Course.objects.update(is_archived=True)
    with pytest.raises(ValidationError, match="archived"):
        services.submit(student, *ids, text="Second")
    page = as_user(student).get(url("assignment_detail", *ids)).content.decode()
    assert "First" in page and "archived" in page and "Replace your work" not in page


@pytest.mark.django_db(transaction=True)
def test_submitting_twice_at_the_same_moment(student, ids, upload_folder):
    start, errors = threading.Barrier(2, timeout=10), []

    def run(name):
        try:
            start.wait()
            services.submit(student, *ids, text=name, file=pdf(f"{name}.pdf"))
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=[name], daemon=True) for name in "ab"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not errors
    submission = Submission.objects.get()
    assert submission.file.original_name == f"{submission.text}.pdf"
    assert len(files_on_disk(upload_folder)) == StoredFile.objects.count() == 1


# Reading work


def test_teacher_sees_the_work_of_every_student(as_user, teacher, student, course, ids):
    services.submit(student, *ids, text="<b>Mine</b>", file=pdf())
    for name in ("Nora", "Gone"):
        Enrolment.objects.create(user=make_user(name), course=course, role=STUDENT)
    Enrolment.objects.filter(user__name="Gone").update(is_active=False)

    def statuses():
        rows = services.list_student_work(teacher, *ids)
        return {row["enrolment"].user.name: row["status"] for row in rows}

    assert statuses() == {"Sam": "Submitted", "Nora": "Not submitted yet"}
    pass_due_date(accepts_late=False)
    Enrolment.objects.filter(user=student).update(is_active=False)
    assert statuses() == {"Sam": "Late", "Nora": "Missing"}

    client = as_user(teacher)
    assert "Unenrolled" in client.get(url("assignment_detail", *ids)).content.decode()
    work = Submission.objects.get()
    page = client.get(url("submission_detail", *ids, work.pk)).content.decode()
    assert "&lt;b&gt;Mine" in page and "<b>Mine" not in page
    response = client.get(url("submission_download", *ids, work.pk))
    assert response["Content-Disposition"] == 'attachment; filename="work.pdf"'
    assert "no-store" in response["Cache-Control"]


def test_only_the_student_and_managers_open_a_submission(
    as_user, admin, teacher, student, outsider, course, ids
):
    work = services.submit(student, *ids, text="Private", file=pdf())
    classmate = make_user("Carl")
    Enrolment.objects.create(user=classmate, course=course, role=STUDENT)
    expected = {admin: 200, teacher: 200, student: 200, classmate: 404, outsider: 404}
    for name in ("submission_detail", "submission_download"):
        page = url(name, *ids, work.pk)
        assert {user: as_user(user).get(page).status_code for user in expected} == expected
    page = as_user(classmate).get(url("assignment_detail", *ids)).content.decode()
    assert "Sam" not in page and "Private" not in page


def test_unenrolled_student_loses_access_to_their_work(as_user, student, ids):
    work = services.submit(student, *ids, text="x", file=pdf())
    Enrolment.objects.filter(user=student).update(is_active=False)
    for page in (url("assignment_detail", *ids), url("submission_download", *ids, work.pk)):
        assert as_user(student).get(page).status_code == 404


def test_teacher_of_another_course_sees_nothing(teacher, student, outsider, category, ids):
    work = services.submit(student, *ids, text="x")
    other = Course.objects.create(category=category, code="MA1", title="Algebra")
    Enrolment.objects.create(user=outsider, course=other, role=TEACHER)
    for course_id in (ids[0], other.pk):
        with pytest.raises(Http404):
            services.get_submission(outsider, course_id, ids[1], work.pk)
        with pytest.raises(Http404):
            services.list_student_work(outsider, course_id, ids[1])


# Roles


def test_role_is_fixed_once_the_student_has_work(as_user, admin, student, course, ids):
    enrolment = Enrolment.objects.get(user=student)
    services.submit(student, *ids, text="x")
    response = as_user(admin).post(url("make_teacher", course.pk, enrolment.pk), follow=True)
    assert "role cannot be changed" in response.content.decode()
    course_services.unenrol(admin, course.pk, enrolment.pk)
    with pytest.raises(ValidationError, match="role cannot be changed"):
        course_services.enrol(admin, course.pk, email=student.email, role=TEACHER)
    course_services.enrol(admin, course.pk, email=student.email, role=STUDENT)
    enrolment.refresh_from_db()
    assert (enrolment.role, enrolment.is_active) == (STUDENT, True)


# Denied access


@pytest.mark.parametrize("hidden", [Course, Section, CourseItem])
def test_hidden_assignment_is_not_found(as_user, teacher, student, ids, hidden):
    work = services.submit(student, *ids, text="x", file=pdf())
    hidden.objects.update(is_visible=False)
    pages = [
        url("assignment_detail", *ids),
        url("submit", *ids),
        url("submission_detail", *ids, work.pk),
        url("submission_download", *ids, work.pk),
    ]
    assert [as_user(student).get(page).status_code for page in pages] == [404] * 4
    assert as_user(student).post(pages[1], {"text": "y"}).status_code == 404
    assert as_user(teacher).get(pages[0]).status_code == 200


def test_only_students_submit(as_user, admin, teacher, outsider, ids):
    for user, status in ((admin, 403), (teacher, 403), (outsider, 404)):
        assert as_user(user).post(url("submit", *ids), {"text": "x"}).status_code == status
    with pytest.raises(PermissionDenied):
        services.submit(teacher, *ids, text="x")
    assert not Submission.objects.exists()


@pytest.mark.parametrize("name", ["assignment_create", "assignment_edit"])
def test_only_managers_change_assignments(
    client, student, outsider, course, section, assignment, ids, name
):
    page = url(name, course.pk, section.pk if name == "assignment_create" else ids[1])
    data = form_data(title="Hacked", section=section.pk)
    for method in ("get", "post"):
        client.logout()
        assert getattr(client, method)(page, data).url.startswith(reverse("login"))
        for user, status in ((student, 403), (outsider, 404)):
            client.force_login(user)
            assert getattr(client, method)(page, data).status_code == status
    assert [item.title for item in CourseItem.objects.all()] == ["Essay"]


def test_archived_assignment_cannot_be_changed(teacher, course, section, ids):
    Course.objects.update(is_archived=True)
    details = {
        "section_id": section.pk,
        "title": "X",
        "is_visible": True,
        "instructions": "",
        "due_at": NOW,
        "max_points": 1,
        "accepts_late": True,
    }
    with pytest.raises(ValidationError, match="archived"):
        services.add_assignment(teacher, course.pk, **details)
    with pytest.raises(ValidationError, match="archived"):
        services.update_assignment(teacher, *ids, **details)


@pytest.mark.parametrize("name", ["assignment_detail", "submit"])
def test_pages_require_sign_in(client, ids, name):
    assert client.get(url(name, *ids)).url.startswith(reverse("login"))
