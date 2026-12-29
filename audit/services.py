"""Writing and searching the log. Callers check permissions: this module depends
on no other, so it cannot know who manages a course."""

from django.db import connection
from django.db.models import Q
from django.utils import timezone

from .models import Entry


def build(actor, action, *, subject=None, course=None, item="", old="", new="", details=""):
    """Return an unsaved entry. `subject` is the user whom the change concerns."""
    return Entry(
        created_at=timezone.now(),
        action=action,
        actor=actor,
        actor_name=actor.name,
        subject=subject,
        subject_name=subject.name if subject else "",
        course_id=course.pk if course else None,
        course_name=str(course) if course else "",
        item_name=item,
        old=old,
        new=new,
        details=details,
    )


def record(actor, action, **facts):
    record_all([build(actor, action, **facts)])


def record_all(entries):
    """Call this in the transaction of the change, so that neither is saved
    without the other."""
    if not connection.in_atomic_block:
        raise RuntimeError("A log entry must be saved together with its change.")
    Entry.objects.bulk_create(entries)


def search(*, course_id=None, course="", person="", action="", by_email=False):
    """Entries, newest first. Names match as they were at the time. `by_email`
    also matches present email addresses."""
    entries = Entry.objects.select_related("actor", "subject").order_by("-pk")
    if course_id is not None:
        entries = entries.filter(course_id=course_id)
    if course:
        entries = entries.filter(course_name__icontains=course)
    if action:
        entries = entries.filter(action=action)
    if person:
        match = Q(actor_name__icontains=person) | Q(subject_name__icontains=person)
        if by_email:
            match |= Q(actor__email__icontains=person) | Q(subject__email__icontains=person)
        entries = entries.filter(match)
    return entries
