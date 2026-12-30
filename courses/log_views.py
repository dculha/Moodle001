"""Pages of the log. They are here because the audit module knows no courses."""

from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_GET

from identity.policy import require_admin

from . import services
from .forms import CourseLogForm, LogForm
from .policy import require_manage

ENTRIES_PER_PAGE = 50


def _show(request, form_class, find, course=None):
    """The caller must have checked access: a mistake in the filter skips `find`."""
    form = form_class(request.GET)
    # Mistakes, such as an unknown type in the address, are shown at their field.
    entries = find(**form.cleaned_data) if form.is_valid() else []
    page = Paginator(entries, ENTRIES_PER_PAGE).get_page(request.GET.get("page"))
    people = services.identify_people(request.user, page.object_list, course)
    rows = [
        {
            "entry": entry,
            "before": services.get_shown_before(request.user, entry),
            "actor": people[entry.actor_id],
            "subject": people.get(entry.subject_id, ""),
        }
        for entry in page.object_list
    ]
    context = {"form": form, "page": page, "rows": rows, "course": course}
    return render(request, "courses/log.html", context)


@require_GET
def full_log(request):
    require_admin(request.user)
    return _show(request, LogForm, lambda **filters: services.search_log(request.user, **filters))


@require_GET
def course_log(request, course_id):
    course, _ = require_manage(request.user, course_id)

    def find(**filters):
        return services.search_course_log(request.user, course_id, **filters)

    return _show(request, CourseLogForm, find, course=course)
