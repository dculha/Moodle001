"""UC-10 acceptance criteria, including denied access. Attempts are in test_quiz_attempts.py."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone
from helpers import edit, make_user, url

from courses import content
from courses.models import Category, Course, CourseItem, Enrolment, Section
from courses.rules import TEACHER
from quizzes import services
from quizzes.models import Option, Question, Quiz
from quizzes.rules import MULTIPLE_CHOICE, SHORT_ANSWER, TRUE_FALSE, check_options

CHOICES = [("Lisbon", False), ("Ankara", True), ("Oslo", False)]
TOO_MANY = "abcdefghijklmnopqrstu"  # 21 answers


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def quiz(teacher, course, section):
    return services.add_quiz(
        teacher,
        course.pk,
        section_id=section.pk,
        title="Capitals",
        is_visible=True,
        instructions="Answer **all** questions",
        due_at=timezone.now() + timedelta(days=1),
        max_attempts=2,
    )


@pytest.fixture
def ids(course, quiz):
    return course.pk, quiz.item_id


@pytest.fixture
def question(teacher, ids):
    return services.add_question(
        teacher, *ids, type=MULTIPLE_CHOICE, text="Capital of Turkey?", points=2, options=CHOICES
    )


def quiz_data(**changes):
    return {
        "title": "Capitals",
        "instructions": "",
        "due_at": "2030-06-01T12:00",
        "max_attempts": "3",
        **changes,
    }


def choice_data(**changes):
    return {
        "text": "Capital of Turkey?",
        "points": "2",
        "option_1": "Lisbon",
        "option_2": "Ankara",
        "correct": "2",
        **changes,
    }


def get_options(question):
    return list(question.options.values_list("text", "is_correct"))


# Rules, without a database


@pytest.mark.parametrize(
    "type, options, allowed",
    [
        (MULTIPLE_CHOICE, CHOICES, True),
        (MULTIPLE_CHOICE, [("A", True)], False),
        (MULTIPLE_CHOICE, [(str(n), n == 0) for n in range(10)], True),
        (MULTIPLE_CHOICE, [(str(n), n == 0) for n in range(11)], False),
        (MULTIPLE_CHOICE, [("A", False), ("B", False)], False),
        (MULTIPLE_CHOICE, [("A", True), ("B", True)], False),
        (MULTIPLE_CHOICE, [("A", True), ("A", False)], False),
        (MULTIPLE_CHOICE, [("A", True), (" ", False)], False),
        (TRUE_FALSE, [("True", False), ("False", True)], True),
        (TRUE_FALSE, [("True", True), ("False", True)], False),
        (TRUE_FALSE, [("Yes", True), ("No", False)], False),
        (SHORT_ANSWER, [("Ankara", True)], True),
        (SHORT_ANSWER, [], False),
        (SHORT_ANSWER, [("Ankara", False)], False),
        (SHORT_ANSWER, [(str(n), True) for n in range(21)], False),
    ],
)
def test_option_rule(type, options, allowed):
    if allowed:
        check_options(type, options)
    else:
        with pytest.raises(ValidationError):
            check_options(type, options)


# The quiz itself


def test_teacher_creates_a_quiz_from_the_course_page(as_user, teacher, course, section):
    client = as_user(teacher)
    button = url("item_create", course.pk, section.pk, "quiz")
    assert button in client.get(url("course_detail", course.pk)).content.decode()
    page = client.get(button).url
    assert not client.get(page).context["form"]["is_visible"].value()
    response = client.post(page, quiz_data(), follow=True)
    quiz = Quiz.objects.get()
    assert "Hidden from students" in response.content.decode()
    assert (quiz.item.title, quiz.item.section, quiz.max_attempts) == ("Capitals", section, 3)
    assert not quiz.item.is_visible
    assert quiz.due_at.isoformat() == "2030-06-01T09:00:00+00:00"  # entered in Istanbul


@pytest.mark.parametrize(
    "field, value",
    [("title", ""), ("due_at", ""), ("max_attempts", ""), ("max_attempts", "0")]
    + [("max_attempts", "11")]
    + [("due_at", f"{year}-01-01T00:00") for year in ("0001", "0203", "1999", "2100", "9999")],
)
def test_required_quiz_details(as_user, teacher, course, section, field, value):
    page = url("quiz_create", course.pk, section.pk)
    response = as_user(teacher).post(page, quiz_data(**{field: value}))
    assert field in response.context["form"].errors
    assert not CourseItem.objects.exists()


def test_teacher_edits_a_quiz(as_user, teacher, course, ids):
    client = as_user(teacher)
    page = client.get(url("item_edit", *ids)).url
    assert "Answer **all** questions" in client.get(page).content.decode()
    other = content.add_section(teacher, course.pk, title="Week 2", is_visible=True)
    edit(client, page, quiz_data(title="Rivers", section=other.pk))
    quiz = Quiz.objects.get()
    assert (quiz.item.title, quiz.item.section, quiz.max_attempts) == ("Rivers", other, 3)
    assert not quiz.item.is_visible


def test_deleting_a_quiz_deletes_its_questions(as_user, teacher, ids, question):
    as_user(teacher).post(url("item_delete", *ids))
    assert not CourseItem.objects.exists() and not Quiz.objects.exists()
    assert not Question.objects.exists() and not Option.objects.exists()


# Questions


def test_adding_each_type_of_question(as_user, teacher, ids):
    client = as_user(teacher)
    client.post(url("question_create", *ids, "choice"), choice_data(option_5="Oslo"))
    data = {"text": "Oslo is in Norway.", "points": "1", "correct": "True"}
    client.post(url("question_create", *ids, "true-false"), data)
    data = {"text": "Capital of Peru?", "points": "3", "accepted": " Lima \n\nLima\nCity  of Lima"}
    client.post(url("question_create", *ids, "short"), data)
    questions = Question.objects.order_by("position")
    assert [get_options(question) for question in questions] == [
        [("Lisbon", False), ("Ankara", True), ("Oslo", False)],
        [("True", True), ("False", False)],
        [("Lima", True), ("City of Lima", True)],
    ]
    page = client.get(url("quiz_detail", *ids))
    assert (page.context["quiz"].question_count, page.context["quiz"].max_points) == (3, 6)


@pytest.mark.parametrize(
    "type, data, field",
    [
        ("choice", choice_data(text=""), "text"),
        ("choice", choice_data(points="0"), "points"),
        ("choice", choice_data(points="1.5"), "points"),
        ("choice", choice_data(option_2=""), "option_2"),
        ("choice", choice_data(correct=""), "correct"),
        ("choice", choice_data(correct="3"), "correct"),
        ("choice", choice_data(option_3="Ankara"), "__all__"),
        ("true-false", {"text": "x", "points": "1"}, "correct"),
        ("short", {"text": "x", "points": "1", "accepted": " \n "}, "accepted"),
        ("short", {"text": "x", "points": "1", "accepted": "x" * 201}, "accepted"),
        ("short", {"text": "x", "points": "1", "accepted": "\n".join(TOO_MANY)}, "__all__"),
    ],
)
def test_incomplete_questions_are_refused(as_user, teacher, ids, type, data, field):
    response = as_user(teacher).post(url("question_create", *ids, type), data)
    assert field in response.context["form"].errors
    assert not Question.objects.exists()


def test_unknown_question_type(as_user, teacher, ids):
    assert as_user(teacher).get(url("question_create", *ids, "essay")).status_code == 404


def test_editing_a_question(as_user, teacher, ids, question):
    client = as_user(teacher)
    page = url("question_edit", *ids, question.pk)
    form = client.get(page).context["form"]
    assert (form["option_2"].value(), form["correct"].value()) == ("Ankara", 2)
    first = question.options.first().pk
    client.post(page, choice_data(option_1="Izmir", points="5"))
    question.refresh_from_db()
    assert question.points == 5
    assert get_options(question) == [("Izmir", False), ("Ankara", True)]
    assert question.options.first().pk == first  # still the same option


@pytest.mark.parametrize(
    "type, options",
    [
        (TRUE_FALSE, [("True", False), ("False", True)]),
        (SHORT_ANSWER, [("Lima", True), ("City of Lima", True)]),
    ],
)
def test_saving_a_question_unchanged(as_user, teacher, ids, type, options):
    question = services.add_question(
        teacher, *ids, type=type, text="Really?", points=1, options=options
    )
    page = url("question_edit", *ids, question.pk)
    client = as_user(teacher)
    client.post(page, client.get(page).context["form"].initial)
    assert get_options(question) == options


def test_moving_and_deleting_questions(as_user, teacher, ids, question):
    second = services.add_question(
        teacher, *ids, type=SHORT_ANSWER, text="Two", points=1, options=[("2", True)]
    )
    client = as_user(teacher)

    def order():
        return list(Question.objects.order_by("position").values_list("pk", flat=True))

    client.post(url("question_move_up", *ids, second.pk))
    assert order() == [second.pk, question.pk]
    client.post(url("question_move_up", *ids, second.pk))  # already first
    client.post(url("question_move_down", *ids, second.pk))
    assert order() == [question.pk, second.pk]
    page = url("question_delete", *ids, question.pk)
    assert "Capital of Turkey?" in client.get(page).content.decode()
    assert order() == [question.pk, second.pk]  # only asks
    client.post(page)
    assert order() == [second.pk]


def test_preview_hides_the_correct_answers(as_user, teacher, ids, question):
    services.add_question(
        teacher, *ids, type=SHORT_ANSWER, text="Peru?", points=1, options=[("Lima", True)]
    )
    page = as_user(teacher).get(url("quiz_preview", *ids)).content.decode()
    assert "Capital of Turkey?" in page and "Ankara" in page and "Peru?" in page
    assert "Lima" not in page and "Correct" not in page and "checked" not in page


def test_question_text_cannot_contain_html(as_user, teacher, ids):
    text = "<script>alert(1)</script>"
    services.add_question(
        teacher, *ids, type=TRUE_FALSE, text=text, points=1,
        options=[("True", True), ("False", False)],
    )
    for name in ("quiz_detail", "quiz_preview"):
        assert text not in as_user(teacher).get(url(name, *ids)).content.decode()


# Denied access


def manage_pages(course, section, ids, question):
    return [
        url("quiz_create", course.pk, section.pk),
        url("quiz_edit", *ids),
        url("quiz_preview", *ids),
        url("question_create", *ids, "choice"),
        url("question_edit", *ids, question.pk),
        url("question_delete", *ids, question.pk),
    ]


def test_student_sees_a_quiz_without_its_questions(as_user, student, ids, question):
    response = as_user(student).get(url("item_detail", *ids), follow=True)
    page = response.content.decode()
    assert "<strong>all</strong>" in page
    assert "Capital of Turkey?" not in page and "Ankara" not in page
    assert "rows" not in response.context


@pytest.mark.parametrize("hidden", ["item", "section", "course"])
def test_students_never_see_a_hidden_quiz(as_user, student, teacher, ids, hidden):
    model = {"item": CourseItem, "section": Section, "course": Course}[hidden]
    model.objects.update(is_visible=False)
    assert as_user(student).get(url("quiz_detail", *ids)).status_code == 404
    assert as_user(teacher).get(url("quiz_detail", *ids)).status_code == 200


def test_students_cannot_manage_quizzes(as_user, student, course, section, ids, question):
    client = as_user(student)
    for page in manage_pages(course, section, ids, question):
        assert client.get(page).status_code == 403, page
        assert client.post(page, choice_data()).status_code in (403, 405), page
    for name in ("question_move_up", "question_move_down"):
        assert client.post(url(name, *ids, question.pk)).status_code == 403
    for service in (services.list_questions, services.get_question):
        args = [question.pk] if service is services.get_question else []
        with pytest.raises(PermissionDenied):
            service(student, *ids, *args)
    assert Question.objects.get().points == 2


@pytest.mark.parametrize("visitor", ["outsider", "other_teacher"])
def test_others_do_not_learn_that_a_quiz_exists(as_user, visitor, course, section, ids, question):
    user = make_user("Olga")
    if visitor == "other_teacher":
        other = Course.objects.create(category=Category.objects.get(), code="X", title="X")
        Enrolment.objects.create(user=user, course=other, role=TEACHER)
    client = as_user(user)
    for page in [url("quiz_detail", *ids), *manage_pages(course, section, ids, question)]:
        assert client.get(page).status_code == 404, page
        assert client.post(page, choice_data()).status_code in (404, 405), page
    assert Question.objects.get().points == 2


def test_nobody_can_use_quizzes_without_signing_in(client, course, section, ids, question):
    for page in [url("quiz_detail", *ids), *manage_pages(course, section, ids, question)]:
        assert client.get(page).url.startswith(url("login"))


def test_a_question_is_only_reached_through_its_own_quiz(teacher, course, section, question):
    other = services.add_quiz(
        teacher,
        course.pk,
        section_id=section.pk,
        title="Other",
        is_visible=True,
        instructions="",
        due_at=timezone.now(),
        max_attempts=1,
    )
    with pytest.raises(Http404):
        services.delete_question(teacher, course.pk, other.item_id, question.pk)


def test_archived_courses_are_read_only(as_user, teacher, course, section, ids, question):
    Course.objects.update(is_archived=True)
    client = as_user(teacher)
    page = client.get(url("quiz_detail", *ids)).content.decode()
    assert "Capital of Turkey?" in page and "Add short answer" not in page
    client.post(url("quiz_create", course.pk, section.pk), quiz_data())
    client.post(url("quiz_edit", *ids), quiz_data(title="Changed", section=section.pk))
    client.post(url("question_create", *ids, "choice"), choice_data())
    client.post(url("question_edit", *ids, question.pk), choice_data(points="9"))
    client.post(url("question_delete", *ids, question.pk))
    client.post(url("question_move_up", *ids, question.pk))
    assert Quiz.objects.get().item.title == "Capitals"
    assert Question.objects.get().points == 2
