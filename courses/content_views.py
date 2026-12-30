"""Pages for sections and items. Course and enrolment pages are in views.py."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from files.services import download

from . import content
from .forms import ITEM_FORMS, SectionForm
from .hooks import external_item_pages, get_panels, item_panels
from .models import ItemType
from .policy import require_manage, require_view
from .rendering import render_markdown
from .rules import get_video_embed_url


def _to_course(course_id, anchor=""):
    """Return to the same place on the course page."""
    return redirect(reverse("course_detail", args=[course_id]) + anchor)


@require_http_methods(["GET", "POST"])
def section_create(request, course_id):
    course, _ = require_manage(request.user, course_id)
    form = SectionForm(request.POST or None, initial={"is_visible": True})
    if form.is_valid():
        try:
            section = content.add_section(request.user, course_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{section.title} was added.")
            return _to_course(course_id, f"#section-{section.pk}")
    context = {"course": course, "form": form, "heading": "Add section"}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def section_edit(request, course_id, section_id):
    section = content.get_section(request.user, course_id, section_id)
    values = content.get_section_values(section)
    form = SectionForm(request.POST or None, initial=values)
    form.track(values)
    if form.is_valid():
        try:
            content.update_section(
                request.user,
                course_id,
                section_id,
                form_version=form.form_version,
                **form.cleaned_data,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The section was saved.")
            return _to_course(course_id, f"#section-{section_id}")
    context = {"course": section.course, "form": form, "heading": f"Edit {section.title}"}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def section_move(request, course_id, section_id, direction):
    if request.method == "POST":
        try:
            content.move_section(request.user, course_id, section_id, direction)
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return _to_course(course_id, f"#section-{section_id}")


@require_http_methods(["GET", "POST"])
def section_delete(request, course_id, section_id):
    if request.method == "POST":
        try:
            section = content.delete_section(request.user, course_id, section_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{section.title} was deleted.")
    return _to_course(course_id)


@require_http_methods(["GET", "POST"])
def item_create(request, course_id, section_id, type):
    section = content.get_section(request.user, course_id, section_id)
    if type in external_item_pages:
        return redirect(external_item_pages[type].create, course_id, section_id)
    if type not in ITEM_FORMS:
        raise Http404("Unknown type of item.")
    form = ITEM_FORMS[type](
        request.POST or None, request.FILES or None, initial={"is_visible": True}
    )
    if form.is_valid():
        try:
            item = content.add_item(
                request.user, course_id, section_id, type=type, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{item.title} was added.")
            return _to_course(course_id, f"#item-{item.pk}")
    heading = f"Add {ItemType(type).label.lower()} to {section.title}"
    context = {"course": section.course, "form": form, "heading": heading}
    return render(request, "courses/content_form.html", context)


@require_GET
def item_detail(request, course_id, item_id):
    item = content.get_item(request.user, course_id, item_id)
    if item.type in external_item_pages:
        return redirect(external_item_pages[item.type].detail, course_id, item_id)
    course, access = require_view(request.user, course_id)
    context = {
        "course": course,
        "access": access,
        "item": item,
        "item_panels": get_panels(item_panels, request.user, course_id),
    }
    if item.type == ItemType.PAGE:
        context["page_html"] = render_markdown(item.text)
    elif item.type == ItemType.VIDEO:
        context["embed_url"] = get_video_embed_url(item.url)
    return render(request, "courses/item_detail.html", context)


@require_GET
@never_cache
def item_download(request, course_id, item_id):
    item = content.get_item(request.user, course_id, item_id)
    if item.type != ItemType.FILE:
        raise Http404("This item is not a file.")
    return download(item.file)


@require_http_methods(["GET", "POST"])
def item_edit(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    item = content.get_item(request.user, course_id, item_id)
    if item.type in external_item_pages:
        return redirect(external_item_pages[item.type].edit, course_id, item_id)
    values = content.get_item_values(item)
    # A form cannot show a file, and would take it for a new upload.
    initial = values | ({"content": None} if item.type == ItemType.FILE else {})
    form = ITEM_FORMS[item.type](
        request.POST or None,
        request.FILES or None,
        initial=initial,
        sections=course.sections.order_by("position"),
    )
    form.track(values)
    if form.is_valid():
        data = dict(form.cleaned_data)
        try:
            content.update_item(
                request.user,
                course_id,
                item_id,
                section_id=data.pop("section").pk,
                form_version=form.form_version,
                **data,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The item was saved.")
            return _to_course(course_id, f"#item-{item_id}")
    context = {"course": course, "form": form, "heading": f"Edit {item.title}", "item": item}
    return render(request, "courses/content_form.html", context)


@require_http_methods(["GET", "POST"])
def item_move(request, course_id, item_id, direction):
    if request.method == "POST":
        try:
            content.move_item(request.user, course_id, item_id, direction)
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return _to_course(course_id, f"#item-{item_id}")


@require_http_methods(["GET", "POST"])
def item_delete(request, course_id, item_id):
    course, _ = require_manage(request.user, course_id)
    if request.method == "POST":
        try:
            item = content.delete_item(request.user, course_id, item_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{item.title} was deleted.")
        return _to_course(course_id)
    item = content.get_item(request.user, course_id, item_id)
    return render(request, "courses/item_delete.html", {"course": course, "item": item})
