"""UC-11 and UC-12 acceptance criteria, including denied access."""

import re
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone
from helpers import edit, make_user, url, wait_until_blocked

from assignments import services as assignment_services
from courses import content
from courses import services as course_services
from courses.models import Course, CourseItem, Enrolment
from courses.rules import STUDENT, TEACHER
from grading import services as grading_services
from quizzes import services
from quizzes.models import Answer, Attempt, Question, Quiz
from quizzes.rules import (
    MULTIPLE_CHOICE,
    SHORT_ANSWER,
    TRUE_FALSE,
    check_can_attempt,
    get_result,
    is_accepted,
)

NOW = timezone.now()
HOUR = timedelta(hours=1)
RIGHT = {"choice": "Ankara", "true-false": "False", "short": "lima"}  # 2 + 1 + 3 points
WRONG = {"choice": "Oslo", "true-false": "True", "short": "Quito"}


@pytest.fixture
def section(teacher, course):
    return content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def add_quiz(teacher, course, section):
    def add(title="Capitals", max_attempts=2):
        quiz = services.add_quiz(
            teacher,
            course.pk,
            section_id=section.pk,
            title=title,
            is_visible=True,
            instructions="",
            due_at=NOW + HOUR,
            max_attempts=max_attempts,
        )
        for type, points, options in (
            (MULTIPLE_CHOICE, 2, [("Oslo", False), ("Ankara", True), ("Rome", False)]),
            (TRUE_FALSE, 1, [("True", False), ("False", True)]),
            (SHORT_ANSWER, 3, [("Lima", True), ("City of Lima", True)]),
        ):
            services.add_question(
                teacher, course.pk, quiz.item_id, type=type, text=f"A {type} question",
                points=points, options=options,
            )
        return quiz

    return add


@pytest.fixture
def quiz(add_quiz):
    return add_quiz()


@pytest.fixture
def ids(course, quiz):
    return course.pk, quiz.item_id


def get_question(type):
    return Question.objects.get(type=type)


def to_form(answers):
    """Turn answers by type of question into what the form sends."""
    sent = {}
    for type, text in answers.items():
        question = get_question(type)
        is_short = type == "short"
        sent[question.pk] = text if is_short else str(question.options.get(text=text).pk)
    return sent


def hand_in(student, ids, answers=RIGHT, **options):
    form = services.get_quiz_form(student, *ids)
    options = {"seen_version": form.version, "seen_used": form.used, **options}
    return services.hand_in(student, *ids, answers=to_form(answers), **options)


def post_data(client, ids, answers):
    """The page's hidden fields together with the answers."""
    page = client.get(url("quiz_take", *ids)).content.decode()
    hidden = dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', page))
    return hidden | {f"question-{pk}": value for pk, value in to_form(answers).items()}


def pass_due_date():
    Quiz.objects.update(due_at=NOW - HOUR)


def page_of(client, name, *args):
    return client.get(url(name, *args)).content.decode()


# Rules, without a database


@pytest.mark.parametrize(
    "now, used, question_count, allowed",
    [
        (NOW, 1, 3, True),  # exactly on the due date
        (NOW + HOUR, 0, 3, False),
        (NOW, 2, 3, False),
        (NOW, 0, 0, False),
    ],
)
def test_attempt_rule(now, used, question_count, allowed):
    def check():
        check_can_attempt(
            now=now, due_at=NOW, used=used, max_attempts=2, question_count=question_count
        )

    if allowed:
        check()
    else:
        with pytest.raises(ValidationError):
            check()


@pytest.mark.parametrize(
    "given, accepted, expected",
    [
        ("  new   YORK ", "New York", True),
        ("ISTANBUL", "İstanbul", True),
        ("ıstanbul", "Istanbul", True),
        ("I\u0307zmir", "izmir", True),  # the dot as a separate character
        ("DIYARBAKIR", "Diyarbakır", True),
        ("İstanbul".lower(), "İstanbul", True),  # leaves a separate dot after the i
        ("istanbul", "İSTANBUL".lower(), True),
        ("Cafe", "Café", False),
        ("Newyork", "New York", False),
    ],
)
def test_short_answer_rule(given, accepted, expected):
    assert is_accepted(given, ["Something else", accepted]) == expected


@pytest.mark.parametrize(
    "best, max_points, now, expected",
    [
        (None, 6, NOW, None),
        (None, 6, NOW + HOUR, 0),
        (4, 6, NOW, 4),
        (4, 6, NOW + HOUR, 4),
        (None, 0, NOW + HOUR, None),  # no questions
    ],
)
def test_result_rule(best, max_points, now, expected):
    assert get_result(best, max_points=max_points, due_at=NOW, now=now) == expected


@pytest.mark.parametrize(
    "best, archived_at, expected",
    [
        (None, NOW - HOUR, None),  # archived while the quiz was open
        (None, NOW + HOUR, 0),
        (None, None, None),  # archived before the time was kept
        (4, NOW - HOUR, 4),
    ],
)
def test_result_rule_in_an_archived_course(best, archived_at, expected):
    result = get_result(
        best, max_points=6, due_at=NOW, now=NOW + 2 * HOUR, is_archived=True,
        archived_at=archived_at,
    )
    assert result == expected


@pytest.mark.parametrize(
    "best, joined_at, expected",
    [
        (None, NOW + HOUR, None),
        (None, NOW, 0),  # exactly on the due date
        (None, None, 0),  # enrolled before the time was kept
        (4, NOW + HOUR, 4),  # the due date was moved
    ],
)
def test_result_rule_for_late_joiners(best, joined_at, expected):
    result = get_result(
        best, max_points=6, due_at=NOW, now=NOW + 2 * HOUR, joined_at=joined_at
    )
    assert result == expected


# UC-11: taking a quiz


def test_student_takes_a_quiz(as_user, student, ids):
    client = as_user(student)
    assert url("quiz_take", *ids) in page_of(client, "quiz_detail", *ids)
    data = post_data(client, ids, {**RIGHT, "true-false": "True"})
    page = client.post(url("quiz_take", *ids), data, follow=True).content.decode()
    assert "Your answers were handed in." in page and "Score: 5 of 6" in page
    attempt = Attempt.objects.get()
    assert (attempt.enrolment.user, attempt.points) == (student, 5)
    assert {str(answer) for answer in attempt.answers.all()} == {"Ankara", "True", "lima"}
    page = page_of(client, "quiz_detail", *ids)
    assert "Your score: 5 of 6" in page and "Try again" in page and "Attempts left: 1" in page


def test_the_best_attempt_counts(as_user, student, ids):
    hand_in(student, ids)
    hand_in(student, ids, WRONG)
    page = page_of(as_user(student), "quiz_detail", *ids)
    assert "Your score: 6 of 6" in page and "You have used all your attempts." in page


def test_attempt_limit_and_due_date(as_user, student, ids):
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    pass_due_date()
    page = client.post(url("quiz_take", *ids), data, follow=True).content.decode()
    assert "Nothing was saved. The due date has passed" in page
    assert not Attempt.objects.exists()
    Quiz.objects.update(due_at=NOW + HOUR, max_attempts=1)
    hand_in(student, ids)
    page = client.get(url("quiz_take", *ids), follow=True).content.decode()
    assert "You have used all your attempts." in page
    with pytest.raises(services.QuizClosed):
        services.hand_in(student, *ids, answers={}, seen_version="", seen_used=1)
    assert Attempt.objects.count() == 1


def test_submitting_the_same_page_twice_uses_one_attempt(as_user, student, ids):
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    client.post(url("quiz_take", *ids), data)
    page = client.post(url("quiz_take", *ids), data, follow=True).content.decode()
    assert "This attempt was already handed in." in page
    assert Attempt.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_simultaneous_attempts_keep_the_limit(student, course, add_quiz):
    ids = course.pk, add_quiz(max_attempts=1).item_id
    form, answers = services.get_quiz_form(student, *ids), to_form(RIGHT)
    refused = []

    def run():
        try:
            services.hand_in(
                student, *ids, answers=answers, seen_version=form.version, seen_used=0
            )
        except ValidationError as error:
            refused.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, daemon=True) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert Attempt.objects.count() == 1 and len(refused) == 3


@pytest.mark.django_db(transaction=True)
def test_handing_in_waits_for_a_correction(teacher, student, ids):
    """Otherwise the attempt could keep a score from before the correction."""
    form, answers = services.get_quiz_form(student, *ids), to_form(RIGHT)
    question = get_question("short")

    def run():
        try:
            services.hand_in(
                student, *ids, answers=answers, seen_version=form.version, seen_used=0
            )
        finally:
            connection.close()

    thread = threading.Thread(target=run, daemon=True)
    with transaction.atomic():
        services.update_question(
            teacher, *ids, question.pk, text=question.text, points=3, options=[("Cusco", True)]
        )
        thread.start()
        wait_until_blocked(thread)
    thread.join(timeout=10)
    assert Attempt.objects.get().points == 3


def test_unanswered_questions_warn_once(as_user, student, ids):
    client = as_user(student)
    data = post_data(client, ids, {"short": "Lima"}) | {
        f"question-{get_question('choice').pk}": ""
    }
    response = client.post(url("quiz_take", *ids), data)
    page = response.content.decode()
    assert "some questions have no answer" in page and 'value="Lima"' in page
    links = [f"#question-title-{get_question(type).pk}" for type in ("choice", "true-false")]
    assert all(link in page for link in links)
    assert f"#question-title-{get_question('short').pk}" not in page
    assert 'name="blank_warned"' in page and not Attempt.objects.exists()
    client.post(url("quiz_take", *ids), data | {"blank_warned": "on"})
    assert Attempt.objects.get().points == 3 and Answer.objects.count() == 1


def test_quiz_changed_while_it_was_open(as_user, teacher, student, ids):
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    question = get_question("true-false")
    services.update_question(
        teacher, *ids, question.pk, text="Reworded", points=1,
        options=[("True", False), ("False", True)],
    )
    response = client.post(url("quiz_take", *ids), data)
    page = response.content.decode()
    assert "the teacher changed the quiz" in page and "Reworded" in page
    assert page.count(" checked") == 2 and 'value="lima"' in page  # answers are kept
    assert not Attempt.objects.exists()
    client.post(url("quiz_take", *ids), data | {"version": response.context["form"].version})
    assert Attempt.objects.get().points == 6


def test_correcting_an_answer_does_not_give_it_away(teacher, student, ids):
    form = services.get_quiz_form(student, *ids)
    question = get_question("true-false")
    services.update_question(
        teacher, *ids, question.pk, text=question.text, points=1,
        options=[("True", True), ("False", False)],
    )
    assert services.get_quiz_form(student, *ids).version == form.version


@pytest.mark.parametrize("answer", ["999999999", "x", "other question", "1\0"])
def test_invalid_choices_are_refused(as_user, student, ids, answer):
    client = as_user(student)
    if answer == "other question":
        answer = to_form({"true-false": "True"}).popitem()[1]
    data = post_data(client, ids, RIGHT) | {f"question-{get_question('choice').pk}": answer}
    page = client.post(url("quiz_take", *ids), data).content.decode()
    assert "Choose one of the options." in page and not Attempt.objects.exists()


@pytest.mark.parametrize("answer", ["x" * 201, "a\0b"])
def test_invalid_text_is_refused(as_user, student, ids, answer):
    client = as_user(student)
    data = post_data(client, ids, {**RIGHT, "short": answer})
    assert client.post(url("quiz_take", *ids), data).status_code == 200
    assert not Attempt.objects.exists()


def test_tampered_hidden_fields_are_refused(as_user, student, ids):
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    for change in ({"used": "x"}, {"used": ""}, {"used": "7"}, {"version": "x"}):
        client.post(url("quiz_take", *ids), data | change)
    client.post(url("quiz_take", *ids), {})
    assert not Attempt.objects.exists()


# UC-12: feedback and results


def test_correct_answers_show_only_after_the_due_date(as_user, student, teacher, ids):
    attempt = hand_in(student, ids, WRONG)
    address = "attempt_detail", *ids, attempt.pk
    client = as_user(student)
    page = page_of(client, *address)
    assert "Score: 0 of 6" in page and "Quito" in page and "after the due date" in page
    for secret in ("Ankara", "Lima", "Not correct", "text-bg-danger"):
        assert secret not in page
    details = services.get_attempt(student, *ids, attempt.pk)
    assert all(row.keys() == {"question", "answer"} for row in details.rows)
    assert "Not correct" in page_of(as_user(teacher), *address)
    pass_due_date()
    page = page_of(as_user(student), *address)
    assert "Ankara" in page and "Lima, City of Lima" in page and page.count("Not correct") == 3


def test_the_form_never_contains_the_correct_answers(as_user, student, ids):
    page = page_of(as_user(student), "quiz_take", *ids)
    assert "Ankara" in page and "Lima" not in page and "correct" not in page.lower()
    for question in services.get_quiz_form(student, *ids).questions:
        assert not hasattr(question, "is_correct")
        assert question.type != "short" or question.options == ()


def test_teacher_sees_every_attempt(as_user, teacher, student, course, ids):
    for name in ("Nora", "Gone", "Left"):
        user = make_user(name)
        Enrolment.objects.create(user=user, course=course, role=STUDENT)
        if name == "Gone":
            hand_in(user, ids)
    Enrolment.objects.filter(user__name__in=["Gone", "Left"]).update(is_active=False)
    hand_in(student, ids, WRONG)
    attempt = hand_in(student, ids)
    results = services.list_results(teacher, *ids)
    assert {row["enrolment"].user.name: row["best"] for row in results} == {
        "Gone": 6, "Nora": None, "Sam": 6,
    }
    page = page_of(as_user(teacher), "quiz_detail", *ids)
    assert "Unenrolled" in page and "Not taken" in page
    page = page_of(as_user(teacher), "attempt_detail", *ids, attempt.pk)
    assert "attempt 2 of Sam" in page and "lima" in page


def test_answers_are_shown_as_plain_text(as_user, teacher, student, ids):
    attempt = hand_in(student, ids, {**RIGHT, "short": "<b>Lima</b>"})
    page = page_of(as_user(teacher), "attempt_detail", *ids, attempt.pk)
    assert "&lt;b&gt;Lima" in page and "<b>Lima" not in page


# Changing a quiz with attempts


def test_correcting_a_question_scores_every_attempt_again(as_user, teacher, student, ids):
    first, second = hand_in(student, ids, WRONG), hand_in(student, ids)
    question = get_question("choice")
    page = url("question_edit", *ids, question.pk)
    client = as_user(teacher)
    form = client.get(page).context["form"]
    assert "option_3" in form.fields and "option_4" not in form.fields
    data = {"text": "x", "option_1": "Oslo!", "option_2": "Ankara", "option_3": "Rome"}
    data |= {"correct": "1", "points": "50", "is_fixed": "on"}
    response = client.post(page, data, follow=True)
    assert "All attempts were scored again." in response.content.decode()
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.points, second.points) == (2, 4)  # the points stayed 2
    assert first.answers.get(question=question).option.text == "Oslo!"

    question = get_question("short")
    data = {"text": "x", "accepted": "Lima\nQuito\nCusco", "is_fixed": "on"}
    client.post(url("question_edit", *ids, question.pk), data)
    first.refresh_from_db()
    assert first.points == 5


def test_attempt_while_a_teacher_edits_a_question(as_user, teacher, student, ids):
    """The teacher's new points and options must not be dropped without a word."""
    question = get_question("choice")
    page = url("question_edit", *ids, question.pk)
    client = as_user(teacher)
    assert 'name="is_fixed"' not in client.get(page).content.decode()
    data = {"text": "New", "option_1": "Oslo", "option_2": "Ankara", "option_3": "Rome"}
    data |= {"option_4": "Bern", "correct": "2", "points": "5"}
    hand_in(student, ids)
    response = as_user(teacher).post(page, data)
    shown = response.content.decode()
    assert response.status_code == 200 and "Nothing was saved, because a student" in shown
    assert 'name="is_fixed"' in shown
    question.refresh_from_db()
    assert (question.text, question.points) == ("A choice question", 2)
    client.post(page, data | {"is_fixed": "on"})
    question.refresh_from_db()
    assert (question.text, question.points, question.options.count()) == ("New", 2, 3)


@pytest.mark.parametrize("has_attempts", [True, False])
def test_reopening_a_quiz_warns_once(as_user, teacher, student, section, ids, has_attempts):
    if has_attempts:
        hand_in(student, ids)
    pass_due_date()
    client = as_user(teacher)
    page = url("quiz_edit", *ids)
    data = {"title": "New", "max_attempts": "2", "section": section.pk, "is_visible": "on"}
    edit(client, page, data | {"due_at": "2020-01-01T12:00"})  # still in the past
    assert Quiz.objects.get().item.title == "New"
    data |= {"due_at": "2090-01-01T12:00"}
    response = edit(client, page, data)
    if has_attempts:
        assert "could already see the correct answers" in response.content.decode()
        assert Quiz.objects.get().due_at.year == 2020
        assert 'name="answers_warned"' in response.content.decode()
        edit(client, page, data | {"answers_warned": "on"})
    assert Quiz.objects.get().due_at.year == 2090


def test_questions_are_fixed_once_there_are_attempts(as_user, teacher, student, ids):
    hand_in(student, ids)
    client = as_user(teacher)
    question = get_question("choice")
    data = {"text": "New", "points": "1", "accepted": "x"}
    client.post(url("question_create", *ids, "short"), data)
    response = client.post(url("question_delete", *ids, question.pk), follow=True)
    assert "cannot be added or removed" in response.content.decode()
    data = {"text": "x", "option_1": "Oslo", "option_2": "", "option_3": "Rome", "correct": "1"}
    data["is_fixed"] = "on"
    response = client.post(url("question_edit", *ids, question.pk), data)
    assert "option_2" in response.context["form"].errors
    old = [(option.text, option.is_correct) for option in question.options.all()]
    for change in ({"points": 9}, {"options": old[:2]}, {"options": [*old, ("New", False)]}):
        with pytest.raises(ValidationError):
            services.update_question(
                teacher, *ids, question.pk,
                **{"text": question.text, "points": 2, "options": old, **change},
            )
    response = client.post(url("item_delete", *ids), follow=True)
    assert "cannot be deleted" in response.content.decode()
    assert Question.objects.count() == 3 and question.options.count() == 3
    assert "Add short answer" not in page_of(client, "quiz_detail", *ids)


def test_role_is_fixed_once_there_is_an_attempt(admin, student, course, ids):
    hand_in(student, ids)
    enrolment = Enrolment.objects.get(user=student)
    with pytest.raises(ValidationError):
        course_services.change_role(admin, course.pk, enrolment.pk, role=TEACHER)


# The gradebook


def test_quizzes_in_the_gradebook_and_total(
    as_user, teacher, student, course, section, add_quiz, ids, django_assert_max_num_queries
):
    assignment = assignment_services.add_assignment(
        teacher, course.pk, section_id=section.pk, title="Essay", is_visible=True,
        instructions="", due_at=NOW + HOUR, max_points=20, accepts_late=True,
    )
    enrolment = Enrolment.objects.get(user=student)
    grading_services.save_grade(
        teacher, course.pk, assignment.item_id, enrolment.pk,
        points=Decimal("15.5"), feedback="", seen_version="",
    )
    grading_services.release_grades(teacher, course.pk, assignment.item_id)

    def check_total(expected):
        for user in (student, teacher):
            page = page_of(as_user(user), "course_grades", course.pk)
            assert expected in page, user.name

    check_total("15.50 of 20 ")  # the quiz is still open
    assert "No score" in page_of(as_user(student), "course_grades", course.pk)
    pass_due_date()
    check_total("15.50 of 26 ")  # not taken counts as 0
    Quiz.objects.update(due_at=NOW + HOUR)
    hand_in(student, ids)
    hand_in(student, ids, WRONG)
    check_total("21.50 of 26 ")
    CourseItem.objects.filter(pk=ids[1]).update(is_visible=False)
    check_total("15.50 of 20 ")
    assert "Capitals" not in page_of(as_user(student), "course_grades", course.pk)
    assert "Capitals" in page_of(as_user(teacher), "course_grades", course.pk)

    CourseItem.objects.update(is_visible=True)
    for name in "abcdefgh":
        Enrolment.objects.create(user=make_user(name), course=course, role=STUDENT)
    client = as_user(teacher)
    with django_assert_max_num_queries(12):  # does not grow with the students
        client.get(url("course_grades", course.pk))


def test_archiving_does_not_turn_open_quizzes_into_zeros(
    as_user, admin, teacher, student, course, ids
):
    as_user(admin).post(url("course_archive", course.pk))
    Quiz.objects.update(due_at=timezone.now())  # passes after archiving
    for user in (student, teacher):
        assert "No grades yet" in page_of(as_user(user), "course_grades", course.pk)
    as_user(admin).post(url("course_unarchive", course.pk))
    assert "0 of 6 " in page_of(as_user(student), "course_grades", course.pk)


def test_past_quizzes_do_not_count_for_late_joiners(as_user, admin, teacher, course, ids):
    nora = make_user("Nora")
    pass_due_date()
    enrolment = course_services.enrol(
        teacher, course.pk, email="nora@example.com", role=STUDENT
    )
    assert "No grades yet" in page_of(as_user(nora), "course_grades", course.pk)
    assert "No grades yet" in page_of(as_user(teacher), "course_grades", course.pk)
    # Enrolling again keeps the first time, so leaving does not remove zeros.
    first = NOW - 2 * HOUR
    Enrolment.objects.filter(pk=enrolment.pk).update(joined_at=first)
    course_services.unenrol(teacher, course.pk, enrolment.pk)
    course_services.enrol(teacher, course.pk, email="nora@example.com", role=STUDENT)
    enrolment.refresh_from_db()
    assert enrolment.joined_at == first
    assert "0 of 6 " in page_of(as_user(nora), "course_grades", course.pk)


def test_quiz_without_questions_does_not_count(as_user, teacher, student, course, ids):
    Question.objects.all().delete()
    pass_due_date()
    assert "No grades yet" in page_of(as_user(student), "course_grades", course.pk)
    assert "No grades yet" in page_of(as_user(teacher), "course_grades", course.pk)


def test_former_student_with_only_a_quiz_stays_in_the_gradebook(
    as_user, teacher, student, course, ids
):
    hand_in(student, ids)
    Enrolment.objects.filter(user=student).update(is_active=False)
    assert "Unenrolled" in page_of(as_user(teacher), "course_grades", course.pk)


# Denied access


@pytest.mark.parametrize("module, page", [(grading_services, "course_grades"), (services, "quiz_take")])
def test_unenrolled_while_the_page_loads(as_user, monkeypatch, student, ids, module, page):
    name = "require_view" if page == "course_grades" else "require_student"
    check = getattr(module, name)

    def check_then_unenrol(*args, **kwargs):
        result = check(*args, **kwargs)
        Enrolment.objects.update(is_active=False)
        return result

    monkeypatch.setattr(module, name, check_then_unenrol)
    args = ids[:1] if page == "course_grades" else ids
    assert as_user(student).get(url(page, *args)).status_code == 404


def test_only_students_of_the_course_take_a_quiz(as_user, client, admin, teacher, outsider, ids):
    page = url("quiz_take", *ids)
    assert client.get(page).url.startswith(url("login"))
    for user, status in ((teacher, 403), (admin, 403), (outsider, 404)):
        assert as_user(user).get(page).status_code == status
        assert as_user(user).post(page, {}).status_code == status
    with pytest.raises(PermissionDenied):
        services.hand_in(teacher, *ids, answers={}, seen_version="", seen_used=0)


def test_hidden_quiz_cannot_be_taken(as_user, student, ids):
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    attempt = hand_in(student, ids)
    CourseItem.objects.update(is_visible=False)
    assert client.get(url("quiz_take", *ids)).status_code == 404
    assert client.post(url("quiz_take", *ids), data).status_code == 404
    assert client.get(url("attempt_detail", *ids, attempt.pk)).status_code == 404


def test_attempts_are_private(as_user, client, admin, teacher, student, outsider, course, ids):
    page = url("attempt_detail", *ids, hand_in(student, ids).pk)
    assert client.get(page).url.startswith(url("login"))
    classmate = make_user("Carl")
    Enrolment.objects.create(user=classmate, course=course, role=STUDENT)
    allowed = ((student, 200), (teacher, 200), (admin, 200), (classmate, 404), (outsider, 404))
    for user, status in allowed:
        assert as_user(user).get(page).status_code == status, user.name
    for name in ("quiz_detail", "course_grades"):
        args = ids if name == "quiz_detail" else ids[:1]
        assert "Sam" not in page_of(as_user(classmate), name, *args)
    with pytest.raises(PermissionDenied):
        services.list_results(student, *ids)
    Enrolment.objects.filter(user=student).update(is_active=False)
    assert as_user(student).get(page).status_code == 404


def test_attempt_is_only_reached_through_its_own_quiz(teacher, student, course, add_quiz, ids):
    attempt = hand_in(student, ids)
    other = add_quiz("Other")
    with pytest.raises(Http404):
        services.get_attempt(teacher, course.pk, other.item_id, attempt.pk)


def test_archived_course_is_read_only(as_user, student, ids):
    attempt = hand_in(student, ids)
    client = as_user(student)
    data = post_data(client, ids, RIGHT)
    Course.objects.update(is_archived=True)
    page = client.post(url("quiz_take", *ids), data, follow=True).content.decode()
    assert "archived" in page and Attempt.objects.count() == 1
    assert client.get(url("attempt_detail", *ids, attempt.pk)).status_code == 200
