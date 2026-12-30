from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from courses.policy import require_manage, require_view
from identity.editing import EditConflict

from . import services
from .export import export_gradebook
from .forms import GradeForm, ItemCategoriesForm, WeightsForm


@require_GET
def course_grades(request, course_id):
    """The whole gradebook for those who manage the course, own grades for students."""
    course, access = require_view(request.user, course_id)
    if access.can_manage:
        context = services.get_gradebook(request.user, course_id)
        template = "grading/gradebook.html"
    else:
        context = services.get_own_grades(request.user, course_id)
        template = "grading/own_grades.html"
    return render(request, template, {"course": course, **context})


@require_GET
@never_cache
def grades_export(request, course_id):
    name, contents = export_gradebook(request.user, course_id)
    return HttpResponse(
        contents,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition_header(True, name)},
    )


@require_http_methods(["GET", "POST"])
def grade(request, course_id, item_id, enrolment_id):
    ids = course_id, item_id, enrolment_id
    course, access = require_manage(request.user, course_id)
    work = services.get_student_work(request.user, *ids)
    values = services.get_grade_values(work.grade)
    form = GradeForm(
        request.POST or None, initial=values, max_points=work.assignment.max_points
    )
    form.track(values)
    # After an unrelated mistake this stays what the teacher first saw, so work
    # that changed in the meantime is still noticed.
    seen_version = request.POST.get("seen_version") if form.is_bound else work.version
    if form.is_valid():
        try:
            saved = services.save_grade(
                request.user,
                *ids,
                seen_version=seen_version,
                form_version=form.form_version,
                **form.cleaned_data,
            )
        except ValidationError as error:
            form.add_error(None, error)
            if isinstance(error, services.WorkChanged | EditConflict):
                work = services.get_student_work(request.user, *ids)
                seen_version = work.version
        else:
            note = "" if saved.released_at else " Students cannot see it until you release it."
            messages.success(request, f"The grade of {work.enrolment.user.name} was saved.{note}")
            return redirect("assignment_detail", course_id, item_id)
    context = {
        "course": course,
        "access": access,
        "work": work,
        "form": form,
        "seen_version": seen_version,
    }
    return render(request, "grading/grade.html", context)


@require_http_methods(["GET", "POST"])
def grade_remove(request, course_id, item_id, enrolment_id):
    ids = course_id, item_id, enrolment_id
    work = services.get_student_work(request.user, *ids)
    if work.grade is None:
        raise Http404("There is no grade.")
    if request.method == "POST":
        try:
            services.remove_grade(request.user, *ids)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"The grade of {work.enrolment.user.name} was removed.")
        # Not the grading page: a former student without work no longer has one.
        return redirect("assignment_detail", course_id, item_id)
    return render(request, "grading/grade_remove.html", {"work": work, "course_id": course_id})


@require_http_methods(["GET", "POST"])
def release_grades(request, course_id, item_id):
    if request.method == "POST":
        try:
            count = services.release_grades(request.user, course_id, item_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            plural = "grade was" if count == 1 else "grades were"
            messages.success(request, f"{count} {plural} released.")
    return redirect("assignment_detail", course_id, item_id)


@require_http_methods(["GET", "POST"])
def grade_weights(request, course_id):
    """Two forms on one page: the categories, and the category of each item."""
    course, access = require_manage(request.user, course_id)
    weighting = services.get_weighting(request.user, course_id)
    sent = request.POST.get("form")
    options = {"categories": weighting.categories, "is_archived": course.is_archived}
    weights_form = WeightsForm(request.POST if sent == "weights" else None, **options)
    items_form = ItemCategoriesForm(
        request.POST if sent == "items" else None, columns=weighting.columns, **options
    )
    seen_version = request.POST.get("seen_version")
    form = {"weights": weights_form, "items": items_form}.get(sent)
    if form:
        try:
            if form.is_valid():
                if form is weights_form:
                    services.save_weights(
                        request.user, course_id, form.get_rows(), seen_version=seen_version
                    )
                else:
                    services.save_item_categories(
                        request.user, course_id, form.get_choices(), seen_version=seen_version
                    )
                messages.success(request, "The changes were saved.")
                return redirect("grade_weights", course_id)
            if seen_version != weighting.version:
                raise services.WeightsChanged
        except services.WeightsChanged as error:
            messages.error(request, error.messages[0])
            return redirect("grade_weights", course_id)
        except ValidationError as error:
            form.add_error(None, error)
    context = {
        "course": course,
        "access": access,
        "weighting": weighting,
        "left_out": [column for column in weighting.columns if not column.category],
        "weights_form": weights_form,
        "items_form": items_form,
    }
    return render(request, "grading/weights.html", context)
