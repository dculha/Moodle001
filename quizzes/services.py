"""Use cases: permission checks and transactions live here."""

from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from courses import content
from courses.models import CourseItem, ItemType
from courses.policy import require_change, require_manage

from .models import Option, Question, QuestionType, Quiz
from .rules import check_options

# Quizzes. They are identified by their course item.


def get_quiz(actor, course_id, item_id):
    """Return a quiz with its `question_count` and `max_points`, or "not found"
    if it is hidden from the actor."""
    item = content.get_item(actor, course_id, item_id)
    quizzes = Quiz.objects.select_related("item__section__course").annotate(
        question_count=Count("questions"), max_points=Coalesce(Sum("questions__points"), 0)
    )
    return get_object_or_404(quizzes, item=item)


@transaction.atomic
def add_quiz(actor, course_id, *, section_id, title, is_visible, **details):
    course, _ = require_change(actor, course_id)
    item = CourseItem(type=ItemType.QUIZ)
    content.place_item(
        course, item, section_id=section_id, title=title, is_visible=is_visible
    )
    item.save()
    return Quiz.objects.create(item=item, **details)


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
):
    course, _ = require_change(actor, course_id)
    quiz = get_quiz(actor, course_id, item_id)
    content.place_item(
        course, quiz.item, section_id=section_id, title=title, is_visible=is_visible
    )
    quiz.item.save()
    quiz.instructions = instructions
    quiz.due_at = due_at
    quiz.max_attempts = max_attempts
    quiz.save()
    return quiz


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
    check_options(question.type, options)
    question.text, question.points = text, points
    question.save()
    _save_options(question, options)
    return question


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
    question.delete()
    return question


def _save_options(question, options):
    for position, (text, is_correct) in enumerate(options):
        Option.objects.update_or_create(
            question=question,
            position=position,
            defaults={"text": text, "is_correct": is_correct},
        )
    question.options.filter(position__gte=len(options)).delete()
