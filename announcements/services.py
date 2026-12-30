"""Use cases: permission checks and transactions live here."""

from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from courses.policy import require_change, require_view
from courses.services import list_own_enrolments

from .hooks import announcement_posted
from .models import Announcement

ON_COURSE_PAGE = 3
ON_DASHBOARD = 5
RECENT = timedelta(days=14)


def _newest_first(announcements):
    return announcements.select_related("author", "course").order_by("-created_at", "-pk")


def list_announcements(actor, course_id):
    course, _ = require_view(actor, course_id)
    return _newest_first(course.announcements)


def get_announcement(actor, course_id, announcement_id):
    return get_object_or_404(list_announcements(actor, course_id), pk=announcement_id)


def list_latest(actor, course_id):
    """For the course page."""
    return list_announcements(actor, course_id)[:ON_COURSE_PAGE]


def list_recent(actor):
    """For the dashboard: recent news from all courses that the actor takes or
    teaches, without archived ones."""
    courses = list_own_enrolments(actor).filter(course__is_archived=False)
    return _newest_first(
        Announcement.objects.filter(
            course__in=courses.order_by().values("course_id"),
            created_at__gte=timezone.now() - RECENT,
        )
    )[:ON_DASHBOARD]


@transaction.atomic
def add_announcement(actor, course_id, *, title, text):
    course, _ = require_change(actor, course_id)
    announcement = Announcement.objects.create(
        course=course, author=actor, title=title, text=text, created_at=timezone.now()
    )
    for notify in announcement_posted:
        notify(announcement)
    return announcement


@transaction.atomic
def update_announcement(actor, course_id, announcement_id, *, title, text):
    """Keeps the author and the place in the list."""
    require_change(actor, course_id)
    announcement = get_announcement(actor, course_id, announcement_id)
    if (title, text) != (announcement.title, announcement.text):
        announcement.title, announcement.text = title, text
        announcement.edited_at = timezone.now()
        announcement.save(update_fields=["title", "text", "edited_at"])
    return announcement


@transaction.atomic
def delete_announcement(actor, course_id, announcement_id):
    require_change(actor, course_id)
    announcement = get_announcement(actor, course_id, announcement_id)
    announcement.delete()
    return announcement
