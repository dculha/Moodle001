"""UC-17 acceptance criteria, including denied access."""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone
from helpers import make_user, url, wait_until_blocked

from assignments import services as assignment_services
from audit.models import Entry
from courses import content
from courses.models import Course, CourseItem, Enrolment
from courses.rules import TEACHER
from grading import services
from grading.models import CategorisedItem, GradeCategory
from grading.rules import Total, calculate_weighted_total, check_weights
from quizzes import services as quiz_services

WEIGHTS = [("Homework", 40), ("Exams", 60)]


@pytest.fixture
def items(teacher, course):
    """Two assignments and a quiz, by title."""
    section = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    general = {
        "section_id": section.pk, "is_visible": True, "instructions": "",
        "due_at": timezone.now() + timedelta(days=1),
    }
    items = {
        title: assignment_services.add_assignment(
            teacher, course.pk, title=title, max_points=maximum, accepts_late=True, **general
        ).item_id
        for title, maximum in (("Essay", 50), ("Final", 100))
    }
    items["Quiz"] = quiz_services.add_quiz(
        teacher, course.pk, title="Quiz", max_attempts=1, **general
    ).item_id
    quiz_services.add_question(
        teacher, course.pk, items["Quiz"], type="short", text="?", points=10,
        options=[("Yes", True)],
    )
    return items


def version(teacher, course):
    return services.get_weighting(teacher, course.pk).version


def set_weights(teacher, course, rows=WEIGHTS):
    services.save_weights(teacher, course.pk, rows, seen_version=version(teacher, course))


def place(teacher, course, items, **names):
    """For example `Essay="Homework"`."""
    pks = {c.name: c.pk for c in GradeCategory.objects.filter(course=course)} | {None: None}
    services.save_item_categories(
        teacher, course.pk, {items[title]: pks[name] for title, name in names.items()},
        seen_version=version(teacher, course),
    )


def give(teacher, student, course, item_id, points, release=True):
    enrolment = Enrolment.objects.get(user=student, course=course)
    services.save_grade(
        teacher, course.pk, item_id, enrolment.pk, points=Decimal(points), feedback="",
        seen_version="",
    )
    if release:
        services.release_grades(teacher, course.pk, item_id)


def totals(teacher, student, course):
    """The percentage, which must be the same for both."""
    own = services.get_own_grades(student, course.pk)["total"]
    [row] = services.get_gradebook(teacher, course.pk)["rows"]
    assert own == row["total"]
    return own and str(own.percentage)


def page_of(client, name, *args):
    return client.get(url(name, *args)).content.decode()


def weights_data(teacher, course, rows=WEIGHTS):
    data = {"form": "weights", "seen_version": version(teacher, course)}
    for index, (name, weight) in enumerate(rows):
        data |= {f"name_{index}": name, f"weight_{index}": weight}
    return data


# Rules, without a database


def test_weighted_total_rule():
    homework, exam = Total(45, 50), Total(60, 100)
    assert calculate_weighted_total([]) is None
    assert calculate_weighted_total([(40, None), (60, None)]) is None
    assert calculate_weighted_total([(40, homework), (60, exam)]).percentage == Decimal("72.0")
    assert calculate_weighted_total([(40, homework), (60, None)]).percentage == Decimal("90.0")
    assert calculate_weighted_total([(40, Total(0, 5)), (60, exam)]).percentage == 36
    # Exactly 62.75, which decimals would miss because of the thirds.
    parts = [(25, Total(1, 3)), (25, Total(2, 3)), (50, Total(Decimal("75.5"), 100))]
    assert calculate_weighted_total(parts).percentage == Decimal("62.8")


@pytest.mark.parametrize(
    "categories, message",
    [
        ([], None),
        ([("All", 100)], None),
        (WEIGHTS, None),
        ([("A", 40), ("B", 50)], "add up to 90%"),
        ([("A", 60), ("B", 50)], "add up to 110%"),
        ([("Exams", 40), ("exams", 60)], "same name"),
        ([("A", 0), ("B", 100)], "between 1% and 100%"),
        ([(str(n), 9) for n in range(11)], "at most 10"),
    ],
)
def test_weights_rule(categories, message):
    if message is None:
        check_weights(categories)
    else:
        with pytest.raises(ValidationError, match=message):
            check_weights(categories)


# Setting up


def test_teacher_sets_weights_and_categories(as_user, teacher, student, course, items):
    client = as_user(teacher)
    page = url("grade_weights", course.pk)
    assert page in page_of(client, "course_grades", course.pk)
    assert "There are no categories" in page_of(client, "grade_weights", course.pk)
    shown = client.post(page, weights_data(teacher, course), follow=True).content.decode()
    assert "The changes were saved." in shown and "3 of these have no category" in shown
    homework, exams = GradeCategory.objects.order_by("pk")
    assert [str(homework), str(exams)] == ["Homework 40%", "Exams 60%"]
    data = {
        "form": "items", "seen_version": version(teacher, course),
        f"item_{items['Essay']}": homework.pk, f"item_{items['Final']}": exams.pk,
        f"item_{items['Quiz']}": "",
    }
    shown = client.post(page, data, follow=True).content.decode()
    assert "1 of these has no category" in shown
    shown = page_of(client, "course_grades", course.pk)
    assert "they do not count in the total: Quiz." in shown
    assert "Weights: Homework 40%, Exams 60%." in shown


def test_renaming_swapping_and_removing(teacher, course, items):
    set_weights(teacher, course)
    place(teacher, course, items, Essay="Homework", Final="Exams")
    homework, exams = GradeCategory.objects.order_by("pk")
    set_weights(teacher, course, [("Exams", 30), ("Homework", 50), None, ("Labs", 20)])
    homework.refresh_from_db()
    assert str(homework) == "Exams 30%"  # the same category with another name
    assert GradeCategory.objects.count() == 3
    set_weights(teacher, course, [None, ("Homework", 80), ("Labs", 20)])
    assert list(CategorisedItem.objects.values_list("item", flat=True)) == [items["Final"]]
    set_weights(teacher, course, [])
    assert not GradeCategory.objects.exists() and not CategorisedItem.objects.exists()


@pytest.mark.parametrize(
    "rows, message",
    [
        ([("Homework", 40)], "The weights add up to 40%."),
        ([("Homework", ""), ("Exams", 100)], "Enter a weight, or clear the name too."),
        ([("", 40), ("Exams", 60)], "Enter a name, or clear the weight too."),
        ([("Homework", "-5"), ("Exams", 105)], "greater than or equal to 1"),
        ([("Homework", "33.3"), ("Exams", "66.7")], "Enter a whole number."),
        ([("x" * 51, 100)], "at most 50 characters"),
    ],
)
def test_wrong_weights_are_refused(as_user, teacher, course, rows, message):
    response = as_user(teacher).post(
        url("grade_weights", course.pk), weights_data(teacher, course, rows)
    )
    page = response.content.decode()
    assert response.status_code == 200 and message in page
    assert str(rows[-1][0]) in page  # what was typed is kept
    assert not GradeCategory.objects.exists() and not Entry.objects.exists()


def test_deleting_an_item_with_a_category(teacher, course, items):
    set_weights(teacher, course)
    place(teacher, course, items, Essay="Homework")
    content.delete_item(teacher, course.pk, items["Essay"])
    assert not CategorisedItem.objects.exists() and GradeCategory.objects.count() == 2


# The total


def test_total_follows_the_weights(as_user, teacher, student, course, items):
    give(teacher, student, course, items["Essay"], 45)
    give(teacher, student, course, items["Final"], 60, release=False)
    assert totals(teacher, student, course) == "90.0"
    set_weights(teacher, course)
    assert totals(teacher, student, course) is None  # nothing has a category
    assert "No total yet" in page_of(as_user(student), "course_grades", course.pk)
    place(teacher, course, items, Essay="Homework", Final="Exams")
    assert totals(teacher, student, course) == "90.0"  # the exam is not released
    page = page_of(as_user(student), "course_grades", course.pk)
    assert "No results yet" in page and "60 of 100" not in page
    services.release_grades(teacher, course.pk, items["Final"])
    assert totals(teacher, student, course) == "72.0"
    page = page_of(as_user(student), "course_grades", course.pk)
    assert "</strong> 72.0%" in page and "105 of 150" not in page
    assert "45 of 50 (90.0%)" in page and "60 of 100 (60.0%)" in page
    assert "No category, does not count" in page  # the quiz
    assert "72.0%" in page_of(as_user(teacher), "course_grades", course.pk)
    CourseItem.objects.filter(pk=items["Final"]).update(is_visible=False)
    assert totals(teacher, student, course) == "90.0"
    CourseItem.objects.filter(pk=items["Final"]).update(is_visible=True)
    set_weights(teacher, course, [])
    assert totals(teacher, student, course) == "70.0"  # as without weights


def test_quizzes_have_weights_too(teacher, student, course, items):
    set_weights(teacher, course)
    place(teacher, course, items, Essay="Homework", Quiz="Exams")
    give(teacher, student, course, items["Essay"], 50)
    form = quiz_services.get_quiz_form(student, course.pk, items["Quiz"])
    quiz_services.hand_in(
        student, course.pk, items["Quiz"], answers={form.questions[0].pk: "No"},
        seen_version=form.version, seen_used=0, blank_warned=True,
    )
    assert totals(teacher, student, course) == "40.0"


def test_number_of_queries_does_not_grow(
    as_user, teacher, student, course, items, django_assert_max_num_queries
):
    rows = [(f"Category {number}", 10) for number in range(10)]
    set_weights(teacher, course, rows)
    place(teacher, course, items, Essay="Category 1", Final="Category 2", Quiz="Category 3")
    for user in (teacher, student):
        client = as_user(user)
        with django_assert_max_num_queries(13):
            client.get(url("course_grades", course.pk))


# The log


def test_changes_are_logged(teacher, course, items):
    set_weights(teacher, course)
    place(teacher, course, items, Essay="Homework", Final="Exams")
    set_weights(teacher, course)  # nothing changed
    place(teacher, course, items, Essay="Homework")
    set_weights(teacher, course, [("Homework", 100), None])
    entries = Entry.objects.order_by("pk").values_list("action", "item_name", "old", "new")
    assert list(entries) == [
        ("weights-changed", "", "", "Homework 40%, Exams 60%"),
        ("category-changed", "Essay", "", "Homework"),
        ("category-changed", "Final", "", "Exams"),
        ("weights-changed", "", "Homework 40%, Exams 60%", "Homework 100%"),
        ("category-changed", "Final", "Exams", ""),
    ]
    assert set(Entry.objects.values_list("actor", "course_id")) == {(teacher.pk, course.pk)}


# Two teachers at once


def test_changes_made_meanwhile_are_not_overwritten(as_user, teacher, course, items):
    client = as_user(teacher)
    page = url("grade_weights", course.pk)
    set_weights(teacher, course)
    homework = GradeCategory.objects.get(name="Homework")
    seen = version(teacher, course)
    for rows in ([("Homework", 10), ("Exams", 90)], [("Homework", 10)]):
        data = weights_data(teacher, course, rows)
        old = {"form": "items", "seen_version": seen, f"item_{items['Essay']}": homework.pk}
        set_weights(teacher, course, [None, ("Exams", 50), ("Labs", 50)])
        for sent in (data, old):
            assert "Nothing was saved" in client.post(page, sent, follow=True).content.decode()
        assert set(map(str, GradeCategory.objects.all())) == {"Exams 50%", "Labs 50%"}
        assert not CategorisedItem.objects.exists()
        set_weights(teacher, course, [("Exams", 40), ("Labs", 60)])
    client.post(page, {"form": "weights", "name_0": "All", "weight_0": 100})  # no version
    assert GradeCategory.objects.count() == 2


def test_giving_a_removed_name_to_another_category(as_user, teacher, course, items):
    """The list looks the same afterwards, but the items' categories do not."""
    set_weights(teacher, course)
    place(teacher, course, items, Essay="Homework", Final="Exams")
    exams = GradeCategory.objects.get(name="Exams")
    Entry.objects.all().delete()
    client = as_user(teacher)
    data = weights_data(teacher, course, [("", ""), WEIGHTS[0], WEIGHTS[1]])
    for _ in range(2):  # a double click still saves once
        shown = client.post(url("grade_weights", course.pk), data, follow=True)
        assert "The changes were saved." in shown.content.decode()
    exams.refresh_from_db()
    assert str(exams) == "Homework 40%"
    assert list(CategorisedItem.objects.values_list("item", "category")) == [
        (items["Final"], exams.pk)
    ]
    assert GradeCategory.objects.count() == 2
    assert Entry.objects.count() == 2  # the weights, and Essay without a category


def test_double_click_saves_once(as_user, teacher, course, items):
    client = as_user(teacher)
    data = weights_data(teacher, course)
    for _ in range(2):
        shown = client.post(url("grade_weights", course.pk), data, follow=True)
        assert "The changes were saved." in shown.content.decode()
    assert GradeCategory.objects.count() == 2 and Entry.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_saving_waits_for_another_change(teacher, admin, course):
    seen, refused = version(teacher, course), []

    def run():
        try:
            services.save_weights(admin, course.pk, [("All", 100)], seen_version=seen)
        except services.WeightsChanged as error:
            refused.append(error)
        finally:
            connection.close()

    thread = threading.Thread(target=run, daemon=True)
    with transaction.atomic():
        set_weights(teacher, course)
        thread.start()
        wait_until_blocked(thread)
    thread.join(timeout=10)
    assert len(refused) == 1
    assert set(map(str, GradeCategory.objects.all())) == {"Homework 40%", "Exams 60%"}


# Denied access


def test_only_managers_set_weights(
    as_user, client, admin, teacher, student, outsider, course, items
):
    page = url("grade_weights", course.pk)
    data = weights_data(teacher, course)
    assert client.get(page).url.startswith(url("login"))
    for user, status in ((student, 403), (outsider, 404)):
        client = as_user(user)
        assert client.get(page).status_code == client.post(page, data).status_code == status
    assert page not in page_of(as_user(student), "course_grades", course.pk)
    for user, error in ((student, PermissionDenied), (outsider, Http404)):
        for call in (
            lambda: services.get_weighting(user, course.pk),
            lambda: services.save_weights(user, course.pk, WEIGHTS, seen_version=""),
            lambda: services.save_item_categories(user, course.pk, {}, seen_version=""),
        ):
            with pytest.raises(error):
                call()
    assert not GradeCategory.objects.exists()
    assert as_user(admin).post(page, data).status_code == 302
    assert GradeCategory.objects.count() == 2


def test_categories_of_another_course_cannot_be_used(teacher, category, course, items):
    other = Course.objects.create(category=category, code="X9", title="Other")
    someone = make_user("Otto")
    Enrolment.objects.create(user=someone, course=other, role=TEACHER)
    set_weights(someone, other)
    set_weights(teacher, course, [("All", 100)])
    foreign = GradeCategory.objects.filter(course=other).first()
    with pytest.raises(services.WeightsChanged):
        services.save_item_categories(
            teacher, course.pk, {items["Essay"]: foreign.pk},
            seen_version=version(teacher, course),
        )
    # Nor can items of another course be changed.
    place(someone, other, items, Essay="Homework")
    assert not CategorisedItem.objects.exists()


def test_archived_course_keeps_its_weights(as_user, teacher, course, items):
    set_weights(teacher, course)
    Course.objects.update(is_archived=True)
    client = as_user(teacher)
    page = page_of(client, "grade_weights", course.pk)
    assert "archived" in page and "Homework" in page and "Save" not in page
    data = weights_data(teacher, course, [("All", 100)])
    client.post(url("grade_weights", course.pk), data)
    with pytest.raises(ValidationError, match="archived"):
        services.save_weights(
            teacher, course.pk, [("All", 100)], seen_version=version(teacher, course)
        )
    assert GradeCategory.objects.count() == 2
