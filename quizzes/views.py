from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from courses import content
from courses.policy import require_manage, require_view
from courses.rendering import render_markdown

from . import services
from .forms import QUESTION_FORMS, QuizForm
from .models import QuestionType


def _to_quiz(course_id, item_id, anchor=""):
    return redirect(reverse("quiz_detail", args=[course_id, item_id]) + anchor)


@require_http_methods(["GET", "POST"])
def quiz_create(request, course_id, section_id):
    section = content.get_section(request.user, course_id, section_id)
    form = QuizForm(request.POST or None, initial={"max_attempts": 1})
    form.fields["is_visible"].help_text = "Leave this off until the questions are ready."
    if form.is_valid():
        try:
            quiz = services.add_quiz(
                request.user, course_id, section_id=section_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{quiz} was added. Now add its questions.")
            return _to_quiz(course_id, quiz.item_id)
    heading = f"Add quiz to {section.title}"
    context = {"course": section.course, "form": form, "heading": heading}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def quiz_edit(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    initial = {
        "title": quiz.item.title,
        "is_visible": quiz.item.is_visible,
        "section": quiz.item.section_id,
        "instructions": quiz.instructions,
        "due_at": quiz.due_at,
        "max_attempts": quiz.max_attempts,
    }
    form = QuizForm(
        request.POST or None,
        initial=initial,
        sections=course.sections.order_by("position"),
    )
    if form.is_valid():
        data = dict(form.cleaned_data)
        try:
            services.update_quiz(
                request.user, course_id, item_id, section_id=data.pop("section").pk, **data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The quiz was saved.")
            return _to_quiz(course_id, item_id)
    context = {"course": course, "form": form, "heading": f"Edit {quiz}"}
    return render(request, "courses/content_form.html", context)


def _render_questions(request, course_id, item_id):
    """The questions with their text as HTML, for those who manage the course."""
    questions = services.list_questions(request.user, course_id, item_id)
    return [
        {"question": question, "text": render_markdown(question.text)} for question in questions
    ]


@require_GET
def quiz_detail(request, course_id, item_id):
    course, access = require_view(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    context = {
        "course": course,
        "access": access,
        "quiz": quiz,
        "instructions": render_markdown(quiz.instructions),
    }
    if access.can_manage:
        context["rows"] = _render_questions(request, course_id, item_id)
        context["question_types"] = QuestionType.choices
    return render(request, "quizzes/quiz_detail.html", context)


@require_GET
def quiz_preview(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    context = {
        "course": course,
        "quiz": quiz,
        "instructions": render_markdown(quiz.instructions),
        "rows": _render_questions(request, course_id, item_id),
    }
    return render(request, "quizzes/quiz_preview.html", context)


# Questions


@require_http_methods(["GET", "POST"])
def question_create(request, course_id, item_id, type):
    course, _ = require_manage(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    if type not in QUESTION_FORMS:
        raise Http404("Unknown type of question.")
    form = QUESTION_FORMS[type](request.POST or None, initial={"points": 1})
    if form.is_valid():
        try:
            question = services.add_question(
                request.user, course_id, item_id, type=type, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The question was added.")
            return _to_quiz(course_id, item_id, f"#question-{question.pk}")
    heading = f"Add {QuestionType(type).label.lower()} question"
    context = {"course": course, "quiz": quiz, "form": form, "heading": heading}
    return render(request, "quizzes/question_form.html", context)


@require_http_methods(["GET", "POST"])
def question_edit(request, course_id, item_id, question_id):
    course, _ = require_manage(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    question = services.get_question(request.user, course_id, item_id, question_id)
    form_class = QUESTION_FORMS[question.type]
    form = form_class(request.POST or None, initial=form_class.get_initial(question))
    if form.is_valid():
        try:
            services.update_question(
                request.user, course_id, item_id, question_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The question was saved.")
            return _to_quiz(course_id, item_id, f"#question-{question_id}")
    heading = f"Edit {question.get_type_display().lower()} question"
    context = {"course": course, "quiz": quiz, "form": form, "heading": heading}
    return render(request, "quizzes/question_form.html", context)


@require_http_methods(["GET", "POST"])
def question_move(request, course_id, item_id, question_id, direction):
    if request.method == "POST":
        try:
            services.move_question(request.user, course_id, item_id, question_id, direction)
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return _to_quiz(course_id, item_id, f"#question-{question_id}")


@require_http_methods(["GET", "POST"])
def question_delete(request, course_id, item_id, question_id):
    course, _ = require_manage(request.user, course_id)
    if request.method == "POST":
        try:
            services.delete_question(request.user, course_id, item_id, question_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, "The question was deleted.")
        return _to_quiz(course_id, item_id)
    context = {
        "course": course,
        "quiz": services.get_quiz(request.user, course_id, item_id),
        "text": render_markdown(
            services.get_question(request.user, course_id, item_id, question_id).text
        ),
    }
    return render(request, "quizzes/question_delete.html", context)
