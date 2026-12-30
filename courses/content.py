"""Use cases for sections and items. Course and enrolment use cases are in services.py."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Prefetch, ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404

from files.services import delete_file, file_transaction, is_same_file
from identity.editing import check_version

from .models import CourseItem, ItemType
from .policy import require_change, require_manage, require_view
from .rules import check_link, get_video_embed_url

UP, DOWN = -1, 1


def list_sections(actor, course_id):
    """The course's sections with their items, both in order, leaving out
    everything hidden unless the actor manages the course."""
    course, access = require_view(actor, course_id)
    sections = course.sections.order_by("position")
    items = CourseItem.objects.select_related("file").order_by("position")
    if not access.can_manage:
        sections, items = sections.filter(is_visible=True), items.filter(is_visible=True)
    return sections.prefetch_related(Prefetch("items", queryset=items))


def get_section(actor, course_id, section_id):
    course, _ = require_manage(actor, course_id)
    return get_object_or_404(course.sections, pk=section_id)


def get_item(actor, course_id, item_id):
    """Return an item, or "not found" if it is hidden from the actor."""
    course, access = require_view(actor, course_id)
    item = _find_item(course, item_id)
    if not access.can_view_item(item.section.is_visible, item.is_visible):
        raise Http404("Item not found.")
    return item


# What the forms for editing show, by field name


def get_section_values(section):
    return {"title": section.title, "is_visible": section.is_visible}


def get_place_values(item):
    """What every type of item has."""
    return {"title": item.title, "is_visible": item.is_visible, "section": item.section}


def get_item_values(item):
    return get_place_values(item) | {"content": _get_content(item)}


# Sections


@transaction.atomic
def add_section(actor, course_id, *, title, is_visible):
    course, _ = require_change(actor, course_id)
    return course.sections.create(
        title=title, is_visible=is_visible, position=next_position(course.sections)
    )


@transaction.atomic
def update_section(actor, course_id, section_id, *, title, is_visible, form_version=None):
    course, _ = require_change(actor, course_id)
    section = get_object_or_404(course.sections, pk=section_id)
    check_version(
        form_version,
        current=get_section_values(section),
        wanted={"title": title, "is_visible": is_visible},
    )
    section.title, section.is_visible = title, is_visible
    section.save(update_fields=["title", "is_visible"])
    return section


@transaction.atomic
def move_section(actor, course_id, section_id, direction):
    course, _ = require_change(actor, course_id)
    section = get_object_or_404(course.sections, pk=section_id)
    swap_places(course.sections, section, direction)
    return section


@transaction.atomic
def delete_section(actor, course_id, section_id):
    course, _ = require_change(actor, course_id)
    section = get_object_or_404(course.sections, pk=section_id)
    if section.items.exists():
        raise ValidationError(
            "Only an empty section can be deleted. Move or delete its items first."
        )
    section.delete()
    return section


# Items. `content` is the text of a page, the address of a link or video, or an upload.


def add_item(actor, course_id, section_id, *, type, title, is_visible, content):
    with file_transaction() as store:
        course, _ = require_change(actor, course_id)
        item = CourseItem(type=ItemType(type))
        place_item(course, item, section_id=section_id, title=title, is_visible=is_visible)
        _set_content(item, content, store)
        item.save()
    return item


def update_item(
    actor, course_id, item_id, *, section_id, title, is_visible, content, form_version=None
):
    """Edit an item. For a file, `content=None` keeps the present one."""
    with file_transaction() as store:
        course, _ = require_change(actor, course_id)
        item = _find_item(course, item_id)
        # The same file again, for example after a double click, is no change.
        keeps_file = item.type == ItemType.FILE and (
            content is None or is_same_file(item.file, content)
        )
        check_version(
            form_version,
            current=get_item_values(item),
            wanted={
                "title": title,
                "is_visible": is_visible,
                "section": section_id,
                "content": item.file if keeps_file else content,
            },
        )
        place_item(course, item, section_id=section_id, title=title, is_visible=is_visible)
        old_file = item.file
        if not keeps_file:
            _set_content(item, content, store)
        item.save()
        if old_file and old_file != item.file:
            delete_file(old_file)
    return item


@transaction.atomic
def move_item(actor, course_id, item_id, direction):
    course, _ = require_change(actor, course_id)
    item = _find_item(course, item_id)
    swap_places(item.section.items, item, direction)
    return item


@transaction.atomic
def delete_item(actor, course_id, item_id):
    course, _ = require_change(actor, course_id)
    item = _find_item(course, item_id)
    try:
        item.delete()
    except ProtectedError:
        raise ValidationError(
            "This item has student work or grades, so it cannot be deleted. "
            "You can hide it instead."
        ) from None
    if item.file:
        delete_file(item.file)
    return item


def place_item(course, item, *, section_id, title, is_visible):
    """Set what every type of item has, without saving. The caller must hold the
    lock from require_change. An item new to a section goes last."""
    if section_id != item.section_id:
        item.section = get_object_or_404(course.sections, pk=section_id)
        item.position = next_position(item.section.items)
    item.title, item.is_visible = title, is_visible


def _find_item(course, item_id):
    items = CourseItem.objects.select_related("section", "file")
    return get_object_or_404(items, pk=item_id, section__course=course)


def _get_content(item):
    """What `_set_content` takes. For a file it is the stored one."""
    if item.type == ItemType.PAGE:
        return item.text
    return item.file if item.type == ItemType.FILE else item.url


def _set_content(item, content, store):
    try:
        if item.type == ItemType.PAGE:
            item.text = content
        elif item.type == ItemType.LINK:
            check_link(content)
            item.url = content
        elif item.type == ItemType.VIDEO:
            get_video_embed_url(content)
            item.url = content
        elif item.type == ItemType.FILE:
            item.file = store(content)
        else:
            raise ValueError(f"Items of type {item.type} are saved by another module.")
    except ValidationError as error:
        raise ValidationError({"content": error.messages}) from None


# Also used for quiz questions. The course is locked during every change, so
# positions cannot collide.


def next_position(siblings):
    highest = siblings.aggregate(highest=Max("position"))["highest"]
    return 0 if highest is None else highest + 1


def swap_places(siblings, moved, direction):
    """Swap places with the neighbour, or do nothing at either end."""
    ordered = list(siblings.order_by("position"))
    index = ordered.index(moved) + direction
    if 0 <= index < len(ordered):
        neighbour = ordered[index]
        moved.position, neighbour.position = neighbour.position, moved.position
        moved.save(update_fields=["position"])
        neighbour.save(update_fields=["position"])
