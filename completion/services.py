"""Use cases: permission checks and transactions live here."""

from collections import defaultdict

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404

from assignments.models import Submission
from courses.models import CourseItem, Enrolment, Role
from courses.policy import require_manage, require_student, require_view
from courses.rules import STUDENT
from courses.services import list_own_enrolments
from quizzes.models import Attempt

from .models import Tick
from .rules import check_can_tick, count_progress

# What makes an item done: a model with an enrolment, and its path to the item.
SOURCES = [(Tick, "item"), (Submission, "assignment__item"), (Attempt, "quiz__item")]


@transaction.atomic
def set_done(actor, course_id, item_id, *, is_done):
    """Mark an item as done, or undo it. Doing either twice changes nothing."""
    course, _ = require_student(actor, course_id, lock=True)
    item = get_object_or_404(_list_items(section__course=course), pk=item_id)
    check_can_tick(item.type)
    enrolment = get_object_or_404(course.enrolments, user_id=actor.pk, is_active=True)
    if is_done:
        Tick.objects.get_or_create(enrolment=enrolment, item=item)
    else:
        Tick.objects.filter(enrolment=enrolment, item=item).delete()


def get_own_items(actor, course_id):
    """Whether the student did each item, by its ID. None for others."""
    course, access = require_view(actor, course_id)
    if access.role != STUDENT:
        return None
    enrolments = course.enrolments.filter(user_id=actor.pk, is_active=True)
    items = _add_is_done(_list_items(section__course=course), enrolments)
    are_done = dict(items.values_list("pk", "is_done"))
    return {"shown": set(are_done), "done": {pk for pk, is_done in are_done.items() if is_done}}


def get_own_progress(actor, course_id):
    """None for anyone but a student."""
    items = get_own_items(actor, course_id)
    return items and count_progress(pk in items["done"] for pk in items["shown"])


def get_dashboard_progress(actor):
    """The progress in each course that the actor takes, by course ID."""
    enrolments = list_own_enrolments(actor).filter(role=Role.STUDENT)
    courses = list(enrolments.values_list("course_id", flat=True))
    if not courses:
        return {}
    items = _add_is_done(
        _list_items(section__course__in=courses),
        Enrolment.objects.filter(user=actor, course__in=courses),
    )
    are_done = defaultdict(list)
    for course_id, is_done in items.values_list("section__course_id", "is_done"):
        are_done[course_id].append(is_done)
    return {course_id: count_progress(values) for course_id, values in are_done.items()}


def get_progress_table(actor, course_id):
    """Every enrolled student by every item that students can see."""
    course, _ = require_manage(actor, course_id)
    items = list(_list_items(section__course=course))
    enrolments = list(
        course.enrolments.filter(role=STUDENT, is_active=True)
        .select_related("user")
        .order_by("user__name", "pk")
    )
    done = set()
    for model, path in SOURCES:
        rows = model.objects.filter(enrolment__in=enrolments, **{f"{path}__in": items})
        done.update(rows.values_list("enrolment_id", path))
    rows = []
    for enrolment in enrolments:
        cells = [(enrolment.pk, item.pk) in done for item in items]
        rows.append(
            {"enrolment": enrolment, "cells": cells, "progress": count_progress(cells)}
        )
    return {"items": items, "rows": rows}


def _list_items(**courses):
    """The items that students can see, in the order of the course page. Whether
    they can see the course is up to the caller."""
    return CourseItem.objects.filter(
        is_visible=True, section__is_visible=True, **courses
    ).order_by("section__position", "position")


def _add_is_done(items, enrolments):
    """`enrolments` are of one student."""
    is_done = [
        Exists(model.objects.filter(**{path: OuterRef("pk")}, enrolment__in=enrolments))
        for model, path in SOURCES
    ]
    return items.annotate(is_done=is_done[0] | is_done[1] | is_done[2])
