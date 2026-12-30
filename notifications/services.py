"""Emails about released grades and new announcements.

They are queued in the transaction of the change. Access and settings are checked
when an email is sent, because they may have changed by then.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from courses.rules import STUDENT

from .models import Notification, NotificationSettings

logger = logging.getLogger(__name__)

RETRY_AFTER = timedelta(minutes=5)
GIVE_UP_AFTER = timedelta(days=1)


# Settings


def get_settings(user):
    row = NotificationSettings.objects.filter(user=user).first() or NotificationSettings()
    return {"grades": row.grades, "announcements": row.announcements}


def save_settings(actor, *, grades, announcements):
    NotificationSettings.objects.update_or_create(
        user=actor, defaults={"grades": grades, "announcements": announcements}
    )


# Queueing. The callers have checked permissions and hold a transaction.


def queue_announcement(announcement):
    course = announcement.course
    if not course.is_visible:
        return
    enrolments = course.enrolments.filter(is_active=True).exclude(user=announcement.author_id)
    _queue({"enrolment": enrolment, "announcement": announcement} for enrolment in enrolments)


def queue_grades(assignment, grades):
    if _is_item_visible(assignment.item):
        _queue({"enrolment": grade.enrolment, "grade": grade} for grade in grades)


def _queue(rows):
    now = timezone.now()
    queued = Notification.objects.bulk_create(
        Notification(**row, created_at=now, send_after=now) for row in rows
    )
    if queued and settings.SEND_NOTIFICATIONS_AT_ONCE:
        transaction.on_commit(send_queued)


# Sending


def send_queued():
    while handle_next():
        pass


def handle_next():
    """Handle one email that is due, and say whether there was one."""
    notification = _claim_next()
    if notification is None:
        return False
    try:
        if notification.created_at < timezone.now() - GIVE_UP_AFTER:
            logger.error("Gave up on notification %s", notification.pk)
        elif _may_send(notification):
            _send(notification)
    except Exception:  # one bad email must not hold up the others
        logger.exception("Could not send notification %s, trying later", notification.pk)
    else:
        Notification.objects.filter(pk=notification.pk).delete()
    return True


@transaction.atomic
def _claim_next():
    """Postpone the next one before trying it. So no other process takes it, and
    nothing is locked during the sending, which can be slow."""
    now = timezone.now()
    notification = (
        Notification.objects.select_for_update(skip_locked=True, of=("self",))
        .select_related(
            "enrolment__user",
            "enrolment__course",
            "announcement",
            "grade__assignment__item__section__course",
        )
        .filter(send_after__lte=now)
        # A failed one is due later, so those not tried yet go first.
        .order_by("send_after", "pk")
        .first()
    )
    if notification:
        notification.send_after = now + RETRY_AFTER
        notification.save(update_fields=["send_after"])
    return notification


def _may_send(notification):
    enrolment = notification.enrolment
    course = enrolment.course
    if not (enrolment.is_active and enrolment.user.is_active):
        return False
    if not course.is_visible or course.is_archived:
        return False
    wanted = get_settings(enrolment.user)
    if notification.announcement:
        return wanted["announcements"]
    grade = notification.grade
    return bool(
        wanted["grades"]
        and enrolment.role == STUDENT
        and grade.released_at
        and _is_item_visible(grade.assignment.item)
    )


def _is_item_visible(item):
    section = item.section
    return item.is_visible and section.is_visible and section.course.is_visible


def _send(notification):
    user, course = notification.enrolment.user, notification.enrolment.course
    if notification.announcement:
        template = "announcement"
        title = notification.announcement.title
        subject = f"{course.title}: {title}"
        path = reverse("announcement_detail", args=[course.pk, notification.announcement_id])
    else:
        template = "grade"
        item = notification.grade.assignment.item
        title = item.title
        subject = f"{course.title}: your grade for {title}"
        path = reverse("assignment_detail", args=[course.pk, item.pk])
    context = {
        "user": user,
        "course": course,
        "title": title,
        "link": settings.SITE_URL + path,
        "profile_link": settings.SITE_URL + reverse("profile"),
    }
    body = render_to_string(f"notifications/email/{template}.txt", context)
    # A title can hold a line break, which is not allowed in a subject.
    send_mail(" ".join(subject.split()), body, None, [user.email])
