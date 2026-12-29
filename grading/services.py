"""Use cases: permission checks and transactions live here.

Saving a grade and handing in work both lock the course, so they cannot overlap.
"""

from dataclasses import dataclass

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from assignments.models import Assignment, Submission
from assignments.services import get_assignment
from courses.models import Enrolment
from courses.policy import require_change, require_manage, require_view
from courses.rules import STUDENT

from .models import Grade
from .rules import calculate_total, check_points


class WorkChanged(ValidationError):
    """The student handed in work after the teacher opened the page."""


@dataclass(frozen=True)
class StudentWork:
    assignment: Assignment
    enrolment: Enrolment
    submission: Submission | None
    grade: Grade | None

    @property
    def version(self):
        """Identifies the work that was shown, and changes when it is replaced."""
        return self.submission.submitted_at.isoformat() if self.submission else ""


# Grading


def get_student_work(actor, course_id, item_id, enrolment_id):
    """What a teacher grades: a student, or a former student who has work or a grade."""
    course, _ = require_manage(actor, course_id)
    return _find_student_work(course, get_assignment(actor, course_id, item_id), enrolment_id)


@transaction.atomic
def save_grade(actor, course_id, item_id, enrolment_id, *, points, feedback, seen_version):
    """Give a grade or change it. A new grade stays hidden until it is released;
    a change to a released one shows immediately."""
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    work = _find_student_work(course, assignment, enrolment_id)
    if seen_version != work.version:
        raise WorkChanged(
            "Nothing was saved, because the student handed in work after you opened this "
            "page. The new work is shown here. Check it, then save the grade again."
        )
    check_points(points, assignment.max_points)
    grade = work.grade or Grade(assignment=assignment, enrolment=work.enrolment)
    grade.points, grade.feedback = points, feedback
    grade.grader, grade.graded_at = actor, timezone.now()
    grade.save()
    return grade


@transaction.atomic
def remove_grade(actor, course_id, item_id, enrolment_id):
    """Take a grade back, which lets the student hand in work again."""
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    grade = _find_student_work(course, assignment, enrolment_id).grade
    if grade is None:
        raise Http404("There is no grade.")
    grade.delete()


@transaction.atomic
def release_grades(actor, course_id, item_id):
    """Show students every grade given so far. Returns how many were released."""
    require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    return assignment.grades.filter(released_at=None).update(released_at=timezone.now())


def _find_student_work(course, assignment, enrolment_id):
    enrolment = get_object_or_404(
        course.enrolments.select_related("user"), pk=enrolment_id, role=STUDENT
    )
    submission = (
        assignment.submissions.filter(enrolment=enrolment).select_related("file").first()
    )
    grade = assignment.grades.filter(enrolment=enrolment).select_related("grader").first()
    if not (enrolment.is_active or submission or grade):
        raise Http404("Student not found.")
    return StudentWork(assignment, enrolment, submission, grade)


# Reading grades


def get_own_grade(actor, assignment):
    """The actor's own grade once it is released, or None. The caller must have
    checked that the actor may see the assignment."""
    return assignment.grades.filter(
        enrolment__user_id=actor.pk, enrolment__is_active=True, released_at__isnull=False
    ).first()


def get_own_grades(actor, course_id):
    """The student's released grades for the assignments they can see."""
    course, access = require_view(actor, course_id)
    if access.role != STUDENT:
        raise PermissionDenied("Only a student of this course has grades.")
    assignments = _list_assignments(course).filter(
        item__is_visible=True, item__section__is_visible=True
    )
    grades = {
        grade.assignment_id: grade
        for grade in Grade.objects.filter(
            enrolment__course=course,
            enrolment__user_id=actor.pk,
            released_at__isnull=False,
        )
    }
    rows = [
        {"assignment": assignment, "grade": grades.get(assignment.pk)}
        for assignment in assignments
    ]
    return {"rows": rows, "total": _get_total(rows)}


def get_gradebook(actor, course_id):
    """Every student by every assignment. Former students are included if they
    have work or grades."""
    course, _ = require_manage(actor, course_id)
    assignments = list(_list_assignments(course))
    grades = {
        (grade.enrolment_id, grade.assignment_id): grade
        for grade in Grade.objects.filter(enrolment__course=course)
    }
    with_work = Submission.objects.filter(enrolment__course=course).values("enrolment_id")
    with_grade = Grade.objects.filter(enrolment__course=course).values("enrolment_id")
    enrolments = (
        course.enrolments.filter(role=STUDENT)
        .filter(Q(is_active=True) | Q(pk__in=with_work) | Q(pk__in=with_grade))
        .select_related("user")
        .order_by("user__name", "pk")
    )
    rows = []
    for enrolment in enrolments:
        cells = [
            {"assignment": assignment, "grade": grades.get((enrolment.pk, assignment.pk))}
            for assignment in assignments
        ]
        rows.append({"enrolment": enrolment, "cells": cells, "total": _get_total(cells)})
    return {"assignments": assignments, "rows": rows}


def _list_assignments(course):
    return (
        Assignment.objects.filter(item__section__course=course)
        .select_related("item__section")
        .order_by("item__section__position", "item__position")
    )


def _get_total(cells):
    """Counts only what the student can see, so that both see the same total."""
    return calculate_total(
        (cell["grade"].points, cell["assignment"].max_points)
        for cell in cells
        if cell["grade"]
        and cell["grade"].released_at
        and cell["assignment"].item.is_visible
        and cell["assignment"].item.section.is_visible
    )


# Answers for the modules below, registered in apps.py


def get_grades(assignment):
    """The caller must have checked that the actor manages the course."""
    return {grade.enrolment_id: grade for grade in assignment.grades.all()}


def check_max_points(assignment, max_points):
    highest = assignment.grades.aggregate(highest=Max("points"))["highest"]
    if highest is not None and max_points < highest:
        raise ValidationError(
            {"max_points": f"A student already has {highest} points, so it cannot be lower."}
        )
