from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from courses.policy import require_manage, require_view
from courses.rendering import render_markdown

from . import services
from .forms import AnnouncementForm

ANNOUNCEMENTS_PER_PAGE = 10


@require_GET
def announcement_list(request, course_id):
    course, access = require_view(request.user, course_id)
    announcements = services.list_announcements(request.user, course_id)
    page = Paginator(announcements, ANNOUNCEMENTS_PER_PAGE).get_page(request.GET.get("page"))
    rows = [
        {"announcement": announcement, "text": render_markdown(announcement.text)}
        for announcement in page
    ]
    context = {"course": course, "access": access, "page": page, "rows": rows}
    return render(request, "announcements/list.html", context)


@require_GET
def announcement_detail(request, course_id, announcement_id):
    course, access = require_view(request.user, course_id)
    announcement = services.get_announcement(request.user, course_id, announcement_id)
    context = {
        "course": course,
        "access": access,
        "announcement": announcement,
        "text": render_markdown(announcement.text),
    }
    return render(request, "announcements/detail.html", context)


@require_http_methods(["GET", "POST"])
def announcement_create(request, course_id):
    course, _ = require_manage(request.user, course_id)
    form = AnnouncementForm(request.POST or None)
    if form.is_valid():
        try:
            announcement = services.add_announcement(
                request.user, course_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            note = "" if course.is_visible else (
                " Students see it once the course is visible, but are not emailed about it."
            )
            messages.success(request, f"{announcement.title} was posted.{note}")
            return redirect("announcement_list", course_id)
    context = {"course": course, "form": form, "heading": "Post announcement"}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def announcement_edit(request, course_id, announcement_id):
    course, _ = require_manage(request.user, course_id)
    announcement = services.get_announcement(request.user, course_id, announcement_id)
    form = AnnouncementForm(
        request.POST or None,
        initial={"title": announcement.title, "text": announcement.text},
    )
    if form.is_valid():
        try:
            services.update_announcement(
                request.user, course_id, announcement_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The announcement was saved.")
            return redirect("announcement_detail", course_id, announcement_id)
    context = {"course": course, "form": form, "heading": f"Edit {announcement.title}"}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def announcement_delete(request, course_id, announcement_id):
    course, _ = require_manage(request.user, course_id)
    announcement = services.get_announcement(request.user, course_id, announcement_id)
    if request.method == "POST":
        try:
            services.delete_announcement(request.user, course_id, announcement_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{announcement.title} was deleted.")
        return redirect("announcement_list", course_id)
    context = {"course": course, "announcement": announcement}
    return render(request, "announcements/delete.html", context)
