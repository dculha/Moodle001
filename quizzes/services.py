"""Use cases: permission checks and transactions live here.

Handing in a quiz and changing it both lock the course, so they cannot overlap.
"""

import hashlib
import json
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Exists, Max, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from courses import content
from courses.copying import duplicate
from courses.models import CourseItem, ItemType
from courses.policy import require_change, require_manage, require_student, require_view
from courses.rules import STUDENT
from identity.editing import check_version

from .models import Answer, Attempt, Option, Question, QuestionType, Quiz
from .rules import (
    can_see_answers,
    check_can_attempt,
    check_options,
    get_result,
    is_accepted,
    reopens_with_known_answers,
)

ANSWER_LENGTH = Answer._meta.get_field("text").max_length

# Quizzes. They are identified by their course item.


def get_quiz(actor, course_id, item_id):
    """Return a quiz, or "not found" if it is hidden from the actor."""
    item = content.get_item(actor, course_id, item_id)
    return get_object_or_404(_quizzes(), item=item)


def _quizzes():
    """Quizzes with their `question_count`, `max_points` and `has_attempts`."""
    return Quiz.objects.select_related("item__section__course").annotate(
        question_count=Count("questions"),
        max_points=Coalesce(Sum("questions__points"), 0),
        has_attempts=Exists(Attempt.objects.filter(quiz=OuterRef("pk"))),
    )


@transaction.atomic
def add_quiz(actor, course_id, *, section_id, title, is_visible, **details):
    course, _ = require_change(actor, course_id)
    item = CourseItem(type=ItemType.QUIZ)
    content.place_item(
        course, item, section_id=section_id, title=title, is_visible=is_visible
    )
    item.save()
    return Quiz.objects.create(item=item, **details)


class AnswersKnown(ValidationError):
    """The teacher was not warned yet that students could see the answers."""


def get_quiz_values(quiz):
    """What the form for editing shows, by field name."""
    return content.get_place_values(quiz.item) | {
        "instructions": quiz.instructions,
        "due_at": quiz.due_at,
        "max_attempts": quiz.max_attempts,
    }


@transaction.atomic
def update_quiz(
    actor,
    course_id,
    item_id,
    *,
    section_id,
    title,
    is_visible,
    instructions,
    due_at,
    max_attempts,
    answers_warned=False,
    form_version=None,
):
    """`answers_warned` says that the teacher was warned about opening the quiz
    again after students could see the correct answers."""
    course, _ = require_change(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    check_version(
        form_version,
        current=get_quiz_values(quiz),
        wanted={
            "title": title,
            "is_visible": is_visible,
            "section": section_id,
            "instructions": instructions,
            "due_at": due_at,
            "max_attempts": max_attempts,
        },
    )
    if not answers_warned and reopens_with_known_answers(
        now=timezone.now(),
        old_due_at=quiz.due_at,
        new_due_at=due_at,
        has_attempts=quiz.has_attempts,
    ):
        raise AnswersKnown(
            "Nothing was saved yet. The due date has passed, so students who took this quiz "
            "could already see the correct answers. With a later due date, those with "
            "attempts left can take it again. To change it anyway, save again."
        )
    content.place_item(
        course, quiz.item, section_id=section_id, title=title, is_visible=is_visible
    )
    quiz.item.save()
    quiz.instructions = instructions
    quiz.due_at = due_at
    quiz.max_attempts = max_attempts
    quiz.save()
    return quiz


def copy_quizzes(copy):
    """Part of copying a course, which has checked permissions."""
    quizzes = {
        quiz.pk: duplicate(
            quiz, item_id=copy.items[quiz.item_id].pk, due_at=copy.move_date(quiz.due_at)
        )
        for quiz in Quiz.objects.filter(item__in=copy.items)
    }
    Quiz.objects.bulk_create(quizzes.values())
    questions = {
        question.pk: duplicate(question, quiz_id=quizzes[question.quiz_id].pk)
        for question in Question.objects.filter(quiz__in=quizzes)
    }
    Question.objects.bulk_create(questions.values())
    Option.objects.bulk_create(
        duplicate(option, question_id=questions[option.question_id].pk)
        for option in Option.objects.filter(question__in=questions)
    )


# Questions, including the correct answers, so for those who manage the course only.
# `options` holds the text of each option and whether it is correct.


def list_questions(actor, course_id, item_id):
    require_manage(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    return quiz.questions.order_by("position").prefetch_related("options")


def get_question(actor, course_id, item_id, question_id):
    return get_object_or_404(list_questions(actor, course_id, item_id), pk=question_id)


@transaction.atomic
def add_question(actor, course_id, item_id, *, type, text, points, options):
    require_change(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    _check_no_attempts(quiz)
    question = Question(
        quiz=quiz,
        type=QuestionType(type),
        text=text,
        points=points,
        position=content.next_position(quiz.questions),
    )
    check_options(question.type, options)
    question.save()
    _save_options(question, options)
    return question


@transaction.atomic
def update_question(actor, course_id, item_id, question_id, *, text, points, options):
    require_change(actor, course_id)
    question = get_question(actor, course_id, item_id, question_id)
    quiz = get_quiz(actor, course_id, item_id)
    check_options(question.type, options)
    if quiz.has_attempts:
        if points != question.points:
            raise ValidationError(
                "Students have taken this quiz, so the points cannot be changed."
            )
        # Options keep their position, so that students' choices keep their meaning.
        if question.type != QuestionType.SHORT_ANSWER and len(options) != len(
            question.options.all()
        ):
            raise ValidationError(
                "Students have taken this quiz, so options cannot be added or removed."
            )
    old_text = question.text
    old_options = [(option.text, option.is_correct) for option in question.options.all()]
    question.text, question.points = text, points
    question.save()
    _save_options(question, options)
    if quiz.has_attempts:
        count = _score_again(quiz)
        if (text, options) != (old_text, old_options):
            _record_correction(actor, quiz, question, old_options, options, count)
    return question


def _describe_correct(type, options):
    """Choices include their number, because students' answers follow it: the same
    text at another place is another answer."""
    return ", ".join(
        f"“{text}”" if type == QuestionType.SHORT_ANSWER else f"option {number}: “{text}”"
        for number, (text, is_correct) in enumerate(options, 1)
        if is_correct
    )


def _record_correction(actor, quiz, question, old_options, options, count):
    number = quiz.questions.filter(position__lte=question.position).count()
    old, new = (
        _describe_correct(question.type, choices) for choices in (old_options, options)
    )
    # Without other correct answers, only the wording changed.
    values = {"old": old, "new": new} if old != new else {}
    audit.record(
        actor,
        Action.QUESTION_CORRECTED,
        course=quiz.item.section.course,
        item=quiz.item.title,
        details=f"Question {number}, {'answers' if values else 'wording'} changed, "
        f"{count} attempt{'' if count == 1 else 's'} scored again",
        **values,
    )


@transaction.atomic
def move_question(actor, course_id, item_id, question_id, direction):
    require_change(actor, course_id)
    question = get_question(actor, course_id, item_id, question_id)
    content.swap_places(question.quiz.questions, question, direction)
    return question


@transaction.atomic
def delete_question(actor, course_id, item_id, question_id):
    require_change(actor, course_id)
    question = get_question(actor, course_id, item_id, question_id)
    _check_no_attempts(get_quiz(actor, course_id, item_id))
    question.delete()
    return question


def _check_no_attempts(quiz):
    if quiz.has_attempts:
        raise ValidationError(
            "Students have taken this quiz, so questions cannot be added or removed."
        )


def _save_options(question, options):
    for position, (text, is_correct) in enumerate(options):
        Option.objects.update_or_create(
            question=question,
            position=position,
            defaults={"text": text, "is_correct": is_correct},
        )
    question.options.filter(position__gte=len(options)).delete()


# Taking a quiz


@dataclass(frozen=True)
class StudentQuestion:
    """All that a student may know of a question before the due date. `options`
    holds the ID and text of each choice; short answer questions have none."""

    pk: int
    type: str
    text: str
    points: int
    options: tuple

    @classmethod
    def of(cls, question):
        is_short = question.type == QuestionType.SHORT_ANSWER
        options = () if is_short else ((o.pk, o.text) for o in question.options.all())
        return cls(question.pk, question.type, question.text, question.points, tuple(options))


@dataclass(frozen=True)
class QuizForm:
    """What a student fills in. The form sends `version` and `used` back, which
    shows whether the questions or the student's attempts changed since."""

    quiz: Quiz
    questions: tuple
    used: int

    @property
    def version(self):
        shown = [[q.pk, q.type, q.text, q.points, q.options] for q in self.questions]
        return hashlib.sha256(json.dumps(shown).encode()).hexdigest()


class AlreadyHandedIn(ValidationError):
    """The same page was submitted twice, for example with a double click."""


class QuizChanged(ValidationError):
    """The teacher changed what the student saw."""


class Unanswered(ValidationError):
    """The student was not warned yet about unanswered questions."""


class QuizClosed(ValidationError):
    """The student cannot take the quiz, or not any more."""


def preview_questions(actor, course_id, item_id):
    return [StudentQuestion.of(q) for q in list_questions(actor, course_id, item_id)]


def get_quiz_form(actor, course_id, item_id):
    """Return the questions if the actor may take the quiz now."""
    return _open_quiz(actor, course_id, item_id, now=timezone.now())[0]


def _open_quiz(actor, course_id, item_id, *, now, lock=False, seen_used=None):
    course, _ = require_student(actor, course_id, lock=lock)
    quiz = get_quiz(actor, course_id, item_id)
    # Without the lock, the student may have been unenrolled just now.
    enrolment = get_object_or_404(course.enrolments, user_id=actor.pk, is_active=True)
    used = quiz.attempts.filter(enrolment=enrolment).count()
    if seen_used is not None and seen_used != used:
        raise AlreadyHandedIn("This attempt was already handed in.")
    try:
        check_can_attempt(
            now=now,
            due_at=quiz.due_at,
            used=used,
            max_attempts=quiz.max_attempts,
            question_count=quiz.question_count,
        )
    except ValidationError as error:
        raise QuizClosed(error.messages[0]) from None
    questions = list(quiz.questions.order_by("position").prefetch_related("options"))
    form = QuizForm(quiz, tuple(StudentQuestion.of(question) for question in questions), used)
    return form, questions, enrolment


@transaction.atomic
def hand_in(
    actor, course_id, item_id, *, answers, seen_version, seen_used, blank_warned=False
):
    """Save an attempt and score it. `answers` holds by question ID what the form
    sent: the ID of an option, or text. `blank_warned` says that the student was
    warned about unanswered questions."""
    now = timezone.now()  # before waiting for the lock
    form, questions, enrolment = _open_quiz(
        actor, course_id, item_id, now=now, lock=True, seen_used=seen_used
    )
    if seen_version != form.version:
        raise QuizChanged(
            "Nothing was saved, because the teacher changed the quiz while you were "
            "taking it. Check your answers below, then hand them in again."
        )
    given = {
        question.pk: answer
        for question in questions
        if (answer := _read_answer(question, answers.get(question.pk, "")))
    }
    if len(given) < len(questions) and not blank_warned:
        raise Unanswered("Nothing was saved yet, because some questions have no answer.")
    attempt = Attempt.objects.create(
        quiz=form.quiz, enrolment=enrolment, submitted_at=now, points=_score(questions, given)
    )
    for answer in given.values():
        answer.attempt = attempt
    Answer.objects.bulk_create(given.values())
    return attempt


def _read_answer(question, sent):
    """Return an unsaved answer, or None if there is none."""
    sent = " ".join(sent.split())
    if not sent:
        return None
    if question.type == QuestionType.SHORT_ANSWER:
        if len(sent) > ANSWER_LENGTH or "\0" in sent:
            raise ValidationError(f"An answer can have at most {ANSWER_LENGTH} characters.")
        return Answer(question=question, text=sent)
    for option in question.options.all():
        if str(option.pk) == sent:
            return Answer(question=question, option=option)
    raise ValidationError("Choose one of the options.")


def _is_right(question, answer):
    if answer is None:
        return False
    options = question.options.all()
    if question.type == QuestionType.SHORT_ANSWER:
        return is_accepted(answer.text, [option.text for option in options])
    return any(option.is_correct and option.pk == answer.option_id for option in options)


def _score(questions, answers):
    return sum(q.points for q in questions if _is_right(q, answers.get(q.pk)))


def _score_again(quiz):
    questions = list(quiz.questions.prefetch_related("options"))
    attempts = list(quiz.attempts.prefetch_related("answers"))
    for attempt in attempts:
        answers = {answer.question_id: answer for answer in attempt.answers.all()}
        attempt.points = _score(questions, answers)
    Attempt.objects.bulk_update(attempts, ["points"], batch_size=500)
    return len(attempts)


# Reading attempts


def list_own_attempts(actor, course_id, item_id):
    quiz = get_quiz(actor, course_id, item_id)
    return quiz.attempts.filter(
        enrolment__user_id=actor.pk, enrolment__is_active=True
    ).order_by("pk")


def list_results(actor, course_id, item_id):
    """One row for each student, and for each former student with attempts."""
    course, _ = require_manage(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    attempts = {}
    for attempt in quiz.attempts.order_by("pk"):
        attempts.setdefault(attempt.enrolment_id, []).append(attempt)
    enrolments = (
        course.enrolments.filter(role=STUDENT)
        .filter(Q(is_active=True) | Q(pk__in=attempts))
        .select_related("user")
        .order_by("user__name", "pk")
    )
    return [
        {
            "enrolment": enrolment,
            "attempts": attempts.get(enrolment.pk, []),
            "best": max((a.points for a in attempts.get(enrolment.pk, [])), default=None),
        }
        for enrolment in enrolments
    ]


@dataclass(frozen=True)
class AttemptDetails:
    """`shows_answers` says whether the actor may see which answers are correct.
    Without it the rows have no `is_right` or `correct`."""

    quiz: Quiz
    attempt: Attempt
    number: int
    shows_answers: bool
    rows: list


def get_attempt(actor, course_id, item_id, attempt_id):
    """For the course's teachers, admins and the student who made the attempt.
    Everyone else gets "not found"."""
    _, access = require_view(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    attempt = get_object_or_404(
        quiz.attempts.select_related("enrolment__user"), pk=attempt_id
    )
    if not access.can_manage and attempt.enrolment.user_id != actor.pk:
        raise Http404("Attempt not found.")
    shows_answers = access.can_manage or can_see_answers(
        now=timezone.now(), due_at=quiz.due_at
    )
    answers = {a.question_id: a for a in attempt.answers.select_related("option")}
    rows = []
    for question in quiz.questions.order_by("position").prefetch_related("options"):
        answer = answers.get(question.pk)
        row = {
            "question": StudentQuestion.of(question),
            "answer": str(answer) if answer else "",
        }
        if shows_answers:
            row["is_right"] = _is_right(question, answer)
            row["correct"] = [o.text for o in question.options.all() if o.is_correct]
        rows.append(row)
    number = quiz.attempts.filter(enrolment=attempt.enrolment, pk__lte=attempt.pk).count()
    return AttemptDetails(quiz, attempt, number, shows_answers, rows)


# For the gradebook. The caller must have checked what the actor may see.


def list_course_quizzes(course):
    return _quizzes().filter(item__section__course=course)


def get_course_results(quizzes, enrolments):
    """The points that count, by enrolment ID and quiz ID. Quizzes that do not
    count yet for a student are left out."""
    now = timezone.now()
    best = {
        (row["enrolment_id"], row["quiz_id"]): row["best"]
        for row in Attempt.objects.filter(quiz__in=quizzes, enrolment__in=enrolments)
        .values("enrolment_id", "quiz_id")
        .annotate(best=Max("points"))
    }
    results = {}
    for quiz in quizzes:
        course = quiz.item.section.course
        for enrolment in enrolments:
            key = enrolment.pk, quiz.pk
            points = get_result(
                best.get(key),
                max_points=quiz.max_points,
                due_at=quiz.due_at,
                now=now,
                is_archived=course.is_archived,
                archived_at=course.archived_at,
                joined_at=enrolment.joined_at,
            )
            if points is not None:
                results[key] = points
    return results
