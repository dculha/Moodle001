"""Pages of the log. They are here because the audit module knows no courses."""

from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_GET

from . import services
from .forms import CourseLogForm, LogForm
from .policy import require_manage

ENTRIES_PER_PAGE = 50


def _show(request, form_class, find, **context):
    form = form_class(request.GET)
    # Mistakes, such as an unknown type in the address, are shown at their field.
    entries = find(**form.cleaned_data) if form.is_valid() else []
    page = Paginator(entries, ENTRIES_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "courses/log.html", {"form": form, "page": page, **context})


@require_GET
def full_log(request):
    return _show(request, LogForm, lambda **filters: services.search_log(request.user, **filters))


@require_GET
def course_log(request, course_id):
    course, _ = require_manage(request.user, course_id)

    def find(**filters):
        return services.search_course_log(request.user, course_id, **filters)

    return _show(request, CourseLogForm, find, course=course)
