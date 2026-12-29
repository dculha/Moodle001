from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from courses import content
from courses.policy import require_manage, require_view
from courses.rendering import render_markdown
from courses.rules import STUDENT
from files.services import download

from . import services
from .forms import AssignmentForm, SubmissionForm
from .hooks import grading
from .rules import is_late


@require_http_methods(["GET", "POST"])
def assignment_create(request, course_id, section_id):
    section = content.get_section(request.user, course_id, section_id)
    initial = {"is_visible": True, "max_points": 100}
    form = AssignmentForm(request.POST or None, initial=initial)
    if form.is_valid():
        try:
            assignment = services.add_assignment(
                request.user, course_id, section_id=section_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{assignment.item.title} was added.")
            return redirect("assignment_detail", course_id, assignment.item_id)
    heading = f"Add assignment to {section.title}"
    context = {"course": section.course, "form": form, "heading": heading}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def assignment_edit(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    assignment = services.get_assignment(request.user, course_id, item_id)
    initial = {
        "title": assignment.item.title,
        "is_visible": assignment.item.is_visible,
        "section": assignment.item.section_id,
        "instructions": assignment.instructions,
        "due_at": assignment.due_at,
        "max_points": assignment.max_points,
        "accepts_late": assignment.accepts_late,
    }
    form = AssignmentForm(
        request.POST or None,
        initial=initial,
        sections=course.sections.order_by("position"),
    )
    if form.is_valid():
        data = dict(form.cleaned_data)
        try:
            services.update_assignment(
                request.user, course_id, item_id, section_id=data.pop("section").pk, **data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The assignment was saved.")
            return redirect("assignment_detail", course_id, item_id)
    context = {"course": course, "form": form, "heading": f"Edit {assignment}"}
    return render(request, "courses/content_form.html", context)


@require_GET
def assignment_detail(request, course_id, item_id):
    course, access = require_view(request.user, course_id)
    assignment = services.get_assignment(request.user, course_id, item_id)
    context = {
        "course": course,
        "access": access,
        "assignment": assignment,
        "instructions": render_markdown(assignment.instructions),
    }
    if access.can_manage:
        rows = services.list_student_work(request.user, course_id, item_id)
        context |= {
            "rows": rows,
            "grading": grading,
            "unreleased": sum(
                1 for row in rows if row["grade"] and not row["grade"].released_at
            ),
        }
    if access.role == STUDENT:
        context["is_student"] = True
        context["grade"] = grading.get_own_grade(request.user, assignment)
        context["submission"] = services.get_own_submission(request.user, course_id, item_id)
        try:
            services.check_submission_allowed(request.user, course_id, item_id)
        except ValidationError as error:
            context["closed_reason"] = error.messages[0]
    return render(request, "assignments/assignment_detail.html", context)


@require_http_methods(["GET", "POST"])
def submit(request, course_id, item_id):
    try:
        assignment, _ = services.check_submission_allowed(request.user, course_id, item_id)
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("assignment_detail", course_id, item_id)
    submission = services.get_own_submission(request.user, course_id, item_id)
    form = SubmissionForm(
        request.POST or None,
        request.FILES or None,
        initial={"text": submission.text if submission else ""},
        current_file=submission.file if submission else None,
    )
    if form.is_valid():
        try:
            submission = services.submit(
                request.user,
                course_id,
                item_id,
                late_warned="late_warned" in request.POST,
                **form.cleaned_data,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            late = " It is marked as late." if submission.is_late else ""
            messages.success(request, f"Your work was submitted.{late}")
            return redirect("assignment_detail", course_id, item_id)
    context = {
        "assignment": assignment,
        "submission": submission,
        "form": form,
        "would_be_late": is_late(timezone.now(), assignment.due_at),
    }
    return render(request, "assignments/submit.html", context)


@require_GET
def submission_detail(request, course_id, item_id, submission_id):
    submission = services.get_submission(request.user, course_id, item_id, submission_id)
    return render(request, "assignments/submission_detail.html", {"submission": submission})


@require_GET
@never_cache
def submission_download(request, course_id, item_id, submission_id):
    submission = services.get_submission(request.user, course_id, item_id, submission_id)
    if submission.file is None:
        raise Http404("This submission has no file.")
    return download(submission.file)
