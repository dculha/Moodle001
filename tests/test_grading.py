"""UC-8 and UC-9 acceptance criteria, including denied access."""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from helpers import edit, make_user, url, wait_until_blocked

from assignments import services as assignment_services
from assignments.models import Assignment, Submission
from courses import content
from courses import services as course_services
from courses.models import Course, CourseItem, Enrolment, Section
from courses.rules import STUDENT, TEACHER
from grading import services
from grading.forms import GradeForm
from grading.models import Grade
from grading.rules import calculate_total, check_points

NOW = timezone.now()
HOUR = timedelta(hours=1)


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def add_assignment(teacher, course, section):
    def add(title, max_points=20):
        return assignment_services.add_assignment(
            teacher,
            course.pk,
            section_id=section.pk,
            title=title,
            is_visible=True,
            instructions="",
            due_at=NOW + HOUR,
            max_points=max_points,
            accepts_late=True,
        )

    return add


@pytest.fixture
def assignment(add_assignment):
    return add_assignment("Essay")


@pytest.fixture
def work_ids(course, assignment, student):
    """Course, item and enrolment: what identifies one student's work."""
    return course.pk, assignment.item_id, Enrolment.objects.get(user=student).pk


def give(actor, work_ids, points="15.5", feedback="Well argued"):
    """Grade whatever the student has handed in by now."""
    seen = services.get_student_work(actor, *work_ids).version
    return services.save_grade(
        actor, *work_ids, points=Decimal(points), feedback=feedback, seen_version=seen
    )


def page_of(client, name, *ids):
    return client.get(url(name, *ids)).content.decode()


# Rules, without a database


@pytest.mark.parametrize(
    "points, allowed", [("0", True), ("20", True), ("20.01", False), ("-0.01", False)]
)
def test_points_rule(points, allowed):
    if allowed:
        check_points(Decimal(points), 20)
    else:
        with pytest.raises(ValidationError):
            check_points(Decimal(points), 20)


def test_total_rule():
    assert calculate_total([]) is None
    total = calculate_total([(Decimal("8.5"), 10), (Decimal("0"), 20)])
    assert (total.points, total.max_points) == (Decimal("8.5"), 30)
    assert total.percentage == Decimal("28.3")
    assert calculate_total([(Decimal("1"), 16)]).percentage == Decimal("6.3")  # 6.25 rounds up
    assert calculate_total([(2, 3)]).percentage == Decimal("66.7")  # quizzes only


@pytest.mark.parametrize(
    "text, points",
    [
        ("8.5", "8.5"),
        ("8,5", "8.5"),
        (" 7 ", "7"),
        ("8.555", None),
        ("1,000", None),
        ("1,000.5", None),
        ("NaN", None),
        ("ten", None),
        ("", None),
    ],
)
def test_entering_points(text, points):
    form = GradeForm({"points": text}, max_points=1000)
    assert form.is_valid() == (points is not None)
    if points:
        assert form.cleaned_data["points"] == Decimal(points)


# UC-8: grading


def test_teacher_grades_and_releases(as_user, teacher, student, work_ids):
    course_id, item_id, _ = work_ids
    assignment_services.submit(student, course_id, item_id, text="My essay")
    client = as_user(teacher)
    grade_page = url("grade", *work_ids)
    assert grade_page in page_of(client, "assignment_detail", course_id, item_id)
    response = client.get(grade_page)
    assert "My essay" in response.content.decode()
    data = {
        "points": "15,5",
        "feedback": "Well argued",
        "seen_version": response.context["seen_version"],
    }
    page = edit(client, grade_page, data, follow=True).content.decode()
    assert "until you release it" in page and "Release 1 grade" in page
    grade = Grade.objects.get()
    assert (grade.points, grade.feedback, grade.grader) == (
        Decimal("15.5"),
        "Well argued",
        teacher,
    )

    def student_pages():
        client = as_user(student)
        return [
            page_of(client, "assignment_detail", course_id, item_id),
            page_of(client, "course_grades", course_id),
        ]

    for page in student_pages():
        assert "15.5" not in page and "Well argued" not in page

    release = url("release_grades", course_id, item_id)
    page = as_user(teacher).post(release, follow=True).content.decode()
    assert "1 grade was released" in page and "Not released" not in page
    for page in student_pages():
        assert "15.50 of 20" in page and "Well argued" in page


def test_release_covers_only_grades_given_so_far(teacher, course, assignment, work_ids):
    other = Enrolment.objects.create(user=make_user("Nora"), course=course, role=STUDENT)
    first = give(teacher, work_ids)
    assert services.release_grades(teacher, course.pk, assignment.item_id) == 1
    first.refresh_from_db()
    second = give(teacher, (course.pk, assignment.item_id, other.pk))
    assert second.released_at is None
    released_at = first.released_at
    assert services.release_grades(teacher, course.pk, assignment.item_id) == 1
    first.refresh_from_db()
    assert first.released_at == released_at


def test_changing_a_released_grade_shows_immediately(as_user, teacher, student, work_ids):
    give(teacher, work_ids)
    services.release_grades(teacher, *work_ids[:2])
    give(teacher, work_ids, points="18", feedback="")
    assert Grade.objects.count() == 1
    assert "18 of 20" in page_of(as_user(student), "assignment_detail", *work_ids[:2])


def test_missing_work_can_be_graded(as_user, teacher, work_ids):
    page = edit(
        as_user(teacher),
        url("grade", *work_ids),
        {"points": "0", "seen_version": ""},
        follow=True,
    )
    assert "was saved" in page.content.decode()
    assert Grade.objects.get().points == 0 and not Submission.objects.exists()


@pytest.mark.parametrize("points", ["20.5", "-1", "", "ten"])
def test_invalid_points_are_refused(as_user, teacher, work_ids, points):
    response = edit(
        as_user(teacher),
        url("grade", *work_ids),
        {"points": points, "feedback": "Keep me", "seen_version": ""},
    )
    assert "points" in response.context["form"].errors
    assert "Keep me" in response.content.decode() and not Grade.objects.exists()


@pytest.mark.parametrize("has_earlier_work", [True, False])
def test_work_replaced_while_grading(as_user, teacher, student, work_ids, has_earlier_work):
    if has_earlier_work:
        assignment_services.submit(student, *work_ids[:2], text="Old work")
    client = as_user(teacher)
    address = url("grade", *work_ids)
    seen = client.get(address).context["seen_version"]
    assignment_services.submit(student, *work_ids[:2], text="New work")

    # An unrelated mistake must not hide that the work changed.
    response = edit(client, address, {"points": "ten", "seen_version": seen})
    assert response.context["seen_version"] == seen

    data = {"points": "12", "feedback": "Typed feedback", "seen_version": seen}
    response = edit(client, address, data)
    page = response.content.decode()
    assert "Nothing was saved" in page and "New work" in page and "Typed feedback" in page
    assert not Grade.objects.exists()

    edit(client, address, {**data, "seen_version": response.context["seen_version"]})
    assert Grade.objects.get().points == 12


def test_grading_without_a_version_is_refused(as_user, teacher, work_ids):
    as_user(teacher).post(url("grade", *work_ids), {"points": "5"})
    assert not Grade.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_handing_in_work_waits_for_a_grade_being_saved(teacher, student, work_ids):
    errors = []

    def submit():
        try:
            assignment_services.submit(student, *work_ids[:2], text="Too late")
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    thread = threading.Thread(target=submit, daemon=True)
    with transaction.atomic():
        give(teacher, work_ids)
        thread.start()
        wait_until_blocked(thread)
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert len(errors) == 1 and "graded" in errors[0].messages[0]
    assert not Submission.objects.exists()


def test_removing_a_grade_unlocks_the_work(as_user, teacher, student, work_ids):
    assignment_services.submit(student, *work_ids[:2], text="First")
    give(teacher, work_ids)
    with pytest.raises(ValidationError, match="graded"):
        assignment_services.submit(student, *work_ids[:2], text="Second")
    client = as_user(teacher)
    address = url("grade_remove", *work_ids)
    assert "Remove the grade of Sam?" in client.get(address).content.decode()
    assert Grade.objects.exists()
    client.post(address)
    assert not Grade.objects.exists()
    assert client.post(address).status_code == 404
    assignment_services.submit(student, *work_ids[:2], text="Second")
    assert Submission.objects.get().text == "Second"


def test_removing_the_grade_of_an_unenrolled_student_without_work(as_user, teacher, work_ids):
    give(teacher, work_ids, points="0")
    Enrolment.objects.filter(role=STUDENT).update(is_active=False)
    response = as_user(teacher).post(url("grade_remove", *work_ids), follow=True)
    assert response.status_code == 200
    assert "The grade of Sam was removed." in response.content.decode()
    assert not Grade.objects.exists()


def test_maximum_cannot_go_below_points_given(as_user, teacher, assignment, work_ids, section):
    give(teacher, work_ids, points="15.5")
    data = {"title": "Essay", "due_at": "2030-06-01T12:00", "section": section.pk}
    address = url("assignment_edit", *work_ids[:2])
    response = edit(as_user(teacher), address, {**data, "max_points": "15"})
    assert "15.50 points" in str(response.context["form"].errors["max_points"])
    edit(as_user(teacher), address, {**data, "max_points": "16"})
    assert Assignment.objects.get().max_points == 16


def test_feedback_is_shown_as_plain_text(as_user, teacher, student, work_ids):
    give(teacher, work_ids, feedback="<script>alert(1)</script>")
    services.release_grades(teacher, *work_ids[:2])
    client = as_user(student)
    for name, ids in (("assignment_detail", work_ids[:2]), ("course_grades", work_ids[:1])):
        page = page_of(client, name, *ids)
        assert "&lt;script&gt;alert" in page and "<script>alert" not in page


# What a grade protects


def test_assignment_with_a_grade_cannot_be_deleted(teacher, work_ids):
    give(teacher, work_ids)
    with pytest.raises(ValidationError, match="cannot be deleted"):
        content.delete_item(teacher, *work_ids[:2])


def test_role_is_fixed_once_there_is_a_grade(admin, teacher, work_ids):
    give(teacher, work_ids)
    with pytest.raises(ValidationError, match="role cannot be changed"):
        course_services.change_role(admin, work_ids[0], work_ids[2], role=TEACHER)


def test_unenrolled_student_keeps_the_grade(as_user, teacher, student, course, work_ids):
    never_graded = Enrolment.objects.create(user=make_user("Gone"), course=course, role=STUDENT)
    give(teacher, work_ids)
    services.release_grades(teacher, *work_ids[:2])
    Enrolment.objects.filter(role=STUDENT).update(is_active=False)
    for page in (
        page_of(as_user(teacher), "course_grades", course.pk),
        page_of(as_user(teacher), "assignment_detail", *work_ids[:2]),
    ):
        assert "Sam" in page and "Unenrolled" in page and "15.50" in page
        assert "Gone" not in page
    with pytest.raises(Http404):
        services.get_student_work(teacher, *work_ids[:2], never_graded.pk)
    assert as_user(student).get(url("course_grades", course.pk)).status_code == 404
    give(teacher, work_ids, points="16")  # still possible
    course_services.enrol(teacher, course.pk, email=student.email, role=STUDENT)
    assert "16 of 20" in page_of(as_user(student), "course_grades", course.pk)


# UC-9: viewing grades


def test_both_see_the_same_total(
    as_user, teacher, student, course, add_assignment, django_assert_max_num_queries
):
    enrolment = Enrolment.objects.get(user=student)
    items = {
        title: add_assignment(title, maximum).item_id
        for title, maximum in (("Essay", 20), ("Lab", 10), ("Draft", 50), ("Secret", 40))
    }
    add_assignment("Ungraded", 100)
    points_given = {"Essay": "15.5", "Lab": "0", "Draft": "33.25", "Secret": "39.75"}
    for title, points in points_given.items():
        give(teacher, (course.pk, items[title], enrolment.pk), points=points, feedback=title)
        if title != "Draft":
            services.release_grades(teacher, course.pk, items[title])
    CourseItem.objects.filter(pk=items["Secret"]).update(is_visible=False)

    total = "15.50 of 30 (51.7%)"
    page = page_of(as_user(student), "course_grades", course.pk)
    assert total in page and "Ungraded" in page and "No grade yet" in page
    assert "33.25" not in page and "Secret" not in page and "39.75" not in page

    page = page_of(as_user(teacher), "course_grades", course.pk)
    assert total in page and "33.25" in page and "39.75" in page and "Hidden from students" in page

    CourseItem.objects.filter(pk=items["Secret"]).update(is_visible=True)
    Section.objects.update(is_visible=False)
    page = page_of(as_user(student), "course_grades", course.pk)
    assert "15.50" not in page and "39.75" not in page

    for name in "abcdefgh":
        user = make_user(name)
        Enrolment.objects.create(user=user, course=course, role=STUDENT)
    client = as_user(teacher)
    with django_assert_max_num_queries(11):  # does not grow with the students
        client.get(url("course_grades", course.pk))


def test_no_total_without_released_grades(as_user, teacher, student, work_ids):
    give(teacher, work_ids)
    assert "No grades yet" in page_of(as_user(student), "course_grades", work_ids[0])
    assert "No grades yet" in page_of(as_user(teacher), "course_grades", work_ids[0])


def test_students_see_only_their_own_grades(as_user, teacher, course, work_ids):
    give(teacher, work_ids, points="13.37", feedback="Private words")
    services.release_grades(teacher, *work_ids[:2])
    classmate = make_user("Carl")
    Enrolment.objects.create(user=classmate, course=course, role=STUDENT)
    client = as_user(classmate)
    for name, ids in (("assignment_detail", work_ids[:2]), ("course_grades", work_ids[:1])):
        page = page_of(client, name, *ids)
        assert "13.37" not in page and "Private words" not in page and "Sam" not in page


def test_course_page_links_to_the_grades(as_user, admin, teacher, student, course):
    for user in (admin, teacher, student):
        assert url("course_grades", course.pk) in page_of(as_user(user), "course_detail", course.pk)


# Denied access


def test_only_managers_grade(as_user, client, admin, teacher, student, outsider, work_ids):
    give(teacher, work_ids)
    pages = [
        url("grade", *work_ids),
        url("grade_remove", *work_ids),
        url("release_grades", *work_ids[:2]),
    ]
    data = {"points": "20", "seen_version": ""}
    for page in pages:
        client.logout()
        assert client.post(page, data).url.startswith(reverse("login"))
        assert client.get(page).url.startswith(reverse("login"))
        for user, status in ((student, 403), (outsider, 404)):
            assert as_user(user).post(page, data).status_code == status
    for page in pages[:2]:
        assert as_user(student).get(page).status_code == 403
        assert as_user(outsider).get(page).status_code == 404
        assert as_user(admin).get(page).status_code == 200
    grade = Grade.objects.get()
    assert grade.points == Decimal("15.5") and grade.released_at is None


def test_services_refuse_students(student, work_ids):
    details = {"points": Decimal(20), "feedback": "", "seen_version": ""}
    for action in (
        lambda: services.save_grade(student, *work_ids, **details),
        lambda: services.remove_grade(student, *work_ids),
        lambda: services.release_grades(student, *work_ids[:2]),
        lambda: services.get_student_work(student, *work_ids),
        lambda: services.get_gradebook(student, work_ids[0]),
    ):
        with pytest.raises(PermissionDenied):
            action()


def test_course_grades_are_denied_to_others(as_user, client, student, outsider, course):
    assert client.get(url("course_grades", course.pk)).url.startswith(reverse("login"))
    assert as_user(outsider).get(url("course_grades", course.pk)).status_code == 404
    Course.objects.update(is_visible=False)
    assert as_user(student).get(url("course_grades", course.pk)).status_code == 404


def test_teacher_of_another_course_cannot_grade(teacher, outsider, category, work_ids):
    give(teacher, work_ids)
    other = Course.objects.create(category=category, code="MA1", title="Algebra")
    own = Enrolment.objects.create(user=outsider, course=other, role=TEACHER)
    pupil = Enrolment.objects.create(user=make_user("Pia"), course=other, role=STUDENT)
    _, item_id, enrolment_id = work_ids
    for ids in (work_ids, (other.pk, item_id, enrolment_id), (other.pk, item_id, pupil.pk)):
        with pytest.raises(Http404):
            services.get_student_work(outsider, *ids)
        with pytest.raises(Http404):
            services.remove_grade(outsider, *ids)
    # Nor can a teacher grade someone from elsewhere, or another teacher.
    colleague = Enrolment.objects.get(user=teacher)
    for enrolment in (own, pupil, colleague):
        with pytest.raises(Http404):
            services.get_student_work(teacher, *work_ids[:2], enrolment.pk)


def test_archived_course_grades_are_read_only(as_user, teacher, student, work_ids):
    give(teacher, work_ids)
    services.release_grades(teacher, *work_ids[:2])
    Grade.objects.update(released_at=None)
    Course.objects.update(is_archived=True)
    client = as_user(teacher)
    page = page_of(client, "grade", *work_ids)
    assert "Well argued" in page and "Save grade" not in page
    data = {"points": "1", "seen_version": ""}
    assert "archived" in client.post(url("grade", *work_ids), data).content.decode()
    for address in (url("grade_remove", *work_ids), url("release_grades", *work_ids[:2])):
        assert "archived" in client.post(address, follow=True).content.decode()
    grade = Grade.objects.get()
    assert grade.points == Decimal("15.5") and grade.released_at is None
    Grade.objects.update(released_at=NOW)
    assert "15.50" in page_of(as_user(student), "course_grades", work_ids[0])
