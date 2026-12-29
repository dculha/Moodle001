import re

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from courses import content
from courses.policy import require_manage, require_view
from courses.rendering import render_markdown
from courses.rules import STUDENT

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
    hidden_field = None
    if form.is_valid():
        data = dict(form.cleaned_data)
        try:
            services.update_quiz(
                request.user,
                course_id,
                item_id,
                section_id=data.pop("section").pk,
                answers_warned="answers_warned" in request.POST,
                **data,
            )
        except ValidationError as error:
            form.add_error(None, error)
            if isinstance(error, services.AnswersKnown):
                hidden_field = "answers_warned"
        else:
            messages.success(request, "The quiz was saved.")
            return _to_quiz(course_id, item_id)
    context = {
        "course": course,
        "form": form,
        "heading": f"Edit {quiz}",
        "hidden_field": hidden_field,
    }
    return render(request, "courses/content_form.html", context)


def _render(questions):
    """The questions with their text as HTML."""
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
        questions = services.list_questions(request.user, course_id, item_id)
        context["rows"] = _render(questions)
        context["question_types"] = QuestionType.choices
        context["results"] = services.list_results(request.user, course_id, item_id)
    if access.role == STUDENT:
        attempts = list(services.list_own_attempts(request.user, course_id, item_id))
        context["is_student"] = True
        context["attempts"] = attempts
        context["best"] = max((attempt.points for attempt in attempts), default=None)
        context["attempts_left"] = quiz.max_attempts - len(attempts)
        try:
            services.get_quiz_form(request.user, course_id, item_id)
        except ValidationError as error:
            context["closed_reason"] = error.messages[0]
    return render(request, "quizzes/quiz_detail.html", context)


@require_GET
def quiz_preview(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    quiz = services.get_quiz(request.user, course_id, item_id)
    context = {
        "course": course,
        "quiz": quiz,
        "instructions": render_markdown(quiz.instructions),
        "rows": _render(services.preview_questions(request.user, course_id, item_id)),
    }
    return render(request, "quizzes/quiz_preview.html", context)


# Taking a quiz


@require_http_methods(["GET", "POST"])
@never_cache
def quiz_take(request, course_id, item_id):
    ids = course_id, item_id
    context = {}
    answers = {}
    if request.method == "POST":
        answers = {
            int(name.removeprefix("question-")): value
            for name, value in request.POST.items()
            if re.fullmatch(r"question-[0-9]{1,18}", name)
        }
        used = request.POST.get("used", "")
        try:
            attempt = services.hand_in(
                request.user,
                *ids,
                answers=answers,
                seen_version=request.POST.get("version"),
                seen_used=int(used) if re.fullmatch(r"[0-9]{1,3}", used) else -1,
                blank_warned="blank_warned" in request.POST,
            )
        except services.AlreadyHandedIn as error:
            messages.info(request, error.messages[0])
            return _to_quiz(*ids)
        except services.Unanswered as error:
            context = {"error": error.messages[0], "is_unanswered": True}
        except services.QuizClosed:
            pass  # reported below
        except ValidationError as error:
            context = {"error": error.messages[0]}
        else:
            messages.success(request, "Your answers were handed in.")
            return redirect("attempt_detail", *ids, attempt.pk)
    try:
        form = services.get_quiz_form(request.user, *ids)
    except ValidationError as error:
        note = "Nothing was saved. " if request.method == "POST" else ""
        messages.error(request, note + error.messages[0])
        return _to_quiz(*ids)
    rows = _render(form.questions)
    for row in rows:
        row["answer"] = answers.get(row["question"].pk, "").strip()
    context |= {
        "course_id": course_id,
        "form": form,
        "quiz": form.quiz,
        "attempts_left": form.quiz.max_attempts - form.used,
        "instructions": render_markdown(form.quiz.instructions),
        "rows": rows,
    }
    return render(request, "quizzes/quiz_take.html", context)


@require_GET
@never_cache
def attempt_detail(request, course_id, item_id, attempt_id):
    details = services.get_attempt(request.user, course_id, item_id, attempt_id)
    for row in details.rows:
        row["text"] = render_markdown(row["question"].text)
    context = {
        "course_id": course_id,
        "details": details,
        "is_own": details.attempt.enrolment.user_id == request.user.pk,
    }
    return render(request, "quizzes/attempt_detail.html", context)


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
    form = form_class(
        request.POST or None,
        initial=form_class.get_initial(question),
        fixed_options=len(question.options.all()) if quiz.has_attempts else None,
    )
    if request.method == "POST" and quiz.has_attempts and "is_fixed" not in request.POST:
        # The form ignores such changes, so do not pretend that they were saved.
        form.add_error(
            None,
            "Nothing was saved, because a student handed in this quiz after you opened this "
            "page. The points and the number of options are now fixed. Check the question "
            "below, then save it again.",
        )
    if form.is_valid():
        try:
            services.update_question(
                request.user, course_id, item_id, question_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            note = " All attempts were scored again." if quiz.has_attempts else ""
            messages.success(request, f"The question was saved.{note}")
            return _to_quiz(course_id, item_id, f"#question-{question_id}")
    context = {
        "course": course,
        "quiz": quiz,
        "form": form,
        "heading": f"Edit {question.get_type_display().lower()} question",
        "hidden_field": "is_fixed" if quiz.has_attempts else None,
    }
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
