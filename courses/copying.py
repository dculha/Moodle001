"""Use case for copying a course. Modules built on courses copy their own part."""

from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from files.models import StoredFile
from files.services import delete_file, file_transaction
from identity.policy import require_admin

from .hooks import course_copied
from .models import Course, CourseItem
from .rules import move_due_date
from .services import create_course


@dataclass(frozen=True)
class CourseCopy:
    source: Course
    target: Course
    items: dict[int, CourseItem]  # the new items by the ID of the original
    left_out: list[str]  # titles of items whose file is missing
    days: int

    def move_date(self, due_at: datetime) -> datetime:
        return move_due_date(timezone.localtime(due_at), self.days)


def duplicate(row, **changes):
    """An unsaved copy of a row. Give changed relationships by ID, such as `quiz_id`."""
    values = {
        field.attname: getattr(row, field.attname)
        for field in row._meta.concrete_fields
        if not field.primary_key
    }
    return type(row)(**values | changes)


def copy_course(actor, course_id, *, days, **details):
    """Copy the content of a course to a new, hidden one. `details` are those of
    `create_course`, and `days` is how far to move the due dates."""
    require_admin(actor)
    with file_transaction() as store:
        # Files first, so that nobody has to wait for them while the course is locked.
        files = _copy_files(get_object_or_404(Course, pk=course_id), store)
        source = Course.objects.select_for_update().get(pk=course_id)
        target = create_course(actor, **details)
        items, left_out = _copy_items(source, target, files, store)
        copy = CourseCopy(source, target, items, left_out, days)
        for copy_part in course_copied:
            copy_part(copy)
        direction = "back" if days < 0 else "forward"
        moved = f"moved {abs(days)} days {direction}" if days else "not moved"
        audit.record(
            actor,
            Action.COURSE_COPIED,
            course=target,
            old=str(source),  # shown to admins only
            new=str(target),
            details=f"Due dates {moved}",
        )
    return copy


def _copy_files(course, store):
    """The copied files by the ID of the original, with None for missing ones."""
    files = StoredFile.objects.filter(courseitem__section__course=course)
    return {file.pk: _copy_file(file, store) for file in files}


def _copy_file(file, store):
    try:
        return store(file)
    except FileNotFoundError:
        return None


def _copy_items(source, target, files, store):
    """Return the new items by the ID of the original, and the titles of those left
    out. `files` was made before the course was locked, so it can be outdated."""
    old_sections = list(source.sections.all())
    new_sections = [duplicate(section, course_id=target.pk) for section in old_sections]
    target.sections.bulk_create(new_sections)
    section_ids = {
        old.pk: new.pk for old, new in zip(old_sections, new_sections, strict=True)
    }
    items, left_out = {}, []
    for item in CourseItem.objects.filter(section__course=source).select_related("file"):
        file = None
        if item.file:
            if item.file_id in files:
                file = files.pop(item.file_id)
            else:
                file = _copy_file(item.file, store)
            if file is None:
                _check_can_leave_out(source, item)
                left_out.append(item.title)
                continue
        items[item.pk] = duplicate(
            item, section_id=section_ids[item.section_id], file_id=file.pk if file else None
        )
    CourseItem.objects.bulk_create(items.values())
    for unused in files.values():
        if unused:
            delete_file(unused)
    return items, left_out


def _check_can_leave_out(source, item):
    """In an archived course nobody can replace the missing file."""
    if not source.is_archived:
        raise ValidationError(
            f"Nothing was copied, because the file of “{item.title}” is missing. "
            "Upload it again or delete that item, then copy the course."
        )
