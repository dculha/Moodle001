"""Use case for copying a course. Modules built on courses copy their own part."""

from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from files.services import file_transaction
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
        # Locked, so that nobody changes it halfway. Archived courses are allowed.
        source = get_object_or_404(Course.objects.select_for_update(), pk=course_id)
        target = create_course(actor, **details)
        copy = CourseCopy(source, target, _copy_items(source, target, store), days)
        for copy_part in course_copied:
            copy_part(copy)
        direction = "back" if days < 0 else "forward"
        moved = f"moved {abs(days)} days {direction}" if days else "not moved"
        audit.record(
            actor,
            Action.COURSE_COPIED,
            course=target,
            details=f"From {source}, due dates {moved}",
        )
    return target


def _copy_items(source, target, store):
    old_sections = list(source.sections.all())
    new_sections = [duplicate(section, course_id=target.pk) for section in old_sections]
    target.sections.bulk_create(new_sections)
    section_ids = {
        old.pk: new.pk for old, new in zip(old_sections, new_sections, strict=True)
    }
    items = {
        item.pk: duplicate(
            item,
            section_id=section_ids[item.section_id],
            file_id=_copy_file(item, store).pk if item.file else None,
        )
        for item in CourseItem.objects.filter(section__course=source).select_related("file")
    }
    CourseItem.objects.bulk_create(items.values())
    return items


def _copy_file(item, store):
    try:
        return store(item.file)
    except FileNotFoundError:
        raise ValidationError(
            f"Nothing was copied, because the file of “{item.title}” is missing. "
            "Upload it again or delete that item, then copy the course."
        ) from None
