"""Shared course permission checks, also for the modules that build on courses.

A user who may not see a course gets "not found", so that its existence is not
revealed. A user who can see it but may not do something gets "forbidden".
"""

from django.core.exceptions import PermissionDenied
from django.http import Http404

from identity.policy import is_admin

from .models import Course, Enrolment
from .rules import STUDENT, CourseAccess, check_not_archived


def get_access(actor, course):
    role = None
    if actor.is_active:
        role = (
            Enrolment.objects.filter(user_id=actor.pk, course=course, is_active=True)
            .values_list("role", flat=True)
            .first()
        )
    return CourseAccess(
        is_admin=is_admin(actor),
        role=role,
        is_visible=course.is_visible,
        is_archived=course.is_archived,
    )


def require_view(actor, course_id, courses=None):
    """Return the course and the actor's access to it."""
    courses = Course.objects.select_related("category") if courses is None else courses
    course = courses.filter(pk=course_id).first()
    access = get_access(actor, course) if course else None
    if access is None or not access.can_view:
        raise Http404("Course not found.")
    return course, access


def require_manage(actor, course_id, courses=None):
    course, access = require_view(actor, course_id, courses)
    if not access.can_manage:
        raise PermissionDenied("Only a teacher of this course can do this.")
    return course, access


def require_change(actor, course_id):
    """Like require_manage, but also refuse archived courses and lock the course
    until the transaction ends, so changes to one course happen one at a time."""
    course, access = require_manage(actor, course_id, Course.objects.select_for_update())
    check_not_archived(course.is_archived)
    return course, access


def require_participant(actor, course_id):
    """For taking part: anyone who can open the course, unless it is archived. Locks
    the course as in require_change."""
    course, access = require_view(actor, course_id, Course.objects.select_for_update())
    check_not_archived(course.is_archived)
    return course, access


def require_student(actor, course_id, *, lock=False):
    """For handing in work: the actor must be a student of a course they can see
    that is not archived. `lock` works as in require_change."""
    courses = Course.objects.select_for_update() if lock else None
    course, access = require_view(actor, course_id, courses)
    if access.role != STUDENT:
        raise PermissionDenied("Only a student of this course can do this.")
    check_not_archived(course.is_archived)
    return course, access
