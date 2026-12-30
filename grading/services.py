"""Use cases: permission checks and transactions live here.

Saving a grade and handing in work both lock the course, so they cannot overlap.
"""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from assignments.models import Assignment, Submission
from assignments.services import get_assignment
from audit import services as audit
from audit.models import Action
from courses.copying import duplicate
from courses.models import Enrolment
from courses.policy import require_change, require_manage, require_view
from courses.rules import STUDENT
from identity.editing import check_version
from quizzes.models import Attempt, Quiz
from quizzes.services import get_course_results, list_course_quizzes

from .hooks import grades_released
from .models import CategorisedItem, Grade, GradeCategory
from .rules import calculate_total, calculate_weighted_total, check_points, check_weights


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


def get_grade_values(grade):
    """What the grading form shows. `grade` is None if there is none yet."""
    return {
        "points": grade.points if grade else None,
        "feedback": grade.feedback if grade else "",
    }


def get_student_work(actor, course_id, item_id, enrolment_id):
    """What a teacher grades: a student, or a former student who has work or a grade."""
    course, _ = require_manage(actor, course_id)
    return _find_student_work(course, get_assignment(actor, course_id, item_id), enrolment_id)


@transaction.atomic
def save_grade(
    actor,
    course_id,
    item_id,
    enrolment_id,
    *,
    points,
    feedback,
    seen_version,
    form_version=None,
):
    """Give a grade or change it. A new grade stays hidden until it is released;
    a change to a released one shows immediately. `seen_version` is of the work,
    `form_version` of the grade."""
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    work = _find_student_work(course, assignment, enrolment_id)
    if seen_version != work.version:
        raise WorkChanged(
            "Nothing was saved, because the student handed in work after you opened this "
            "page. The new work is shown here. Check it, then save the grade again."
        )
    check_version(
        form_version,
        current=get_grade_values(work.grade),
        wanted={"points": points, "feedback": feedback},
    )
    check_points(points, assignment.max_points)
    grade = work.grade or Grade(assignment=assignment, enrolment=work.enrolment)
    is_new = grade.pk is None
    old_points, old_feedback = grade.points, grade.feedback
    grade.points, grade.feedback = points, feedback
    grade.grader, grade.graded_at = actor, timezone.now()
    grade.save()
    new = _describe(points, assignment)
    if is_new:
        _record(actor, Action.GRADE_GIVEN, work, new=new)
    elif (points, feedback) != (old_points, old_feedback):
        # The feedback itself is private, so the log does not keep it.
        notes = ["Feedback changed"] if feedback != old_feedback else []
        notes += ["Already released"] if grade.released_at else []
        _record(
            actor,
            Action.GRADE_CHANGED,
            work,
            old=_describe(old_points, assignment),
            new=new,
            details=", ".join(notes),
        )
    return grade


@transaction.atomic
def remove_grade(actor, course_id, item_id, enrolment_id):
    """Take a grade back, which lets the student hand in work again."""
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    work = _find_student_work(course, assignment, enrolment_id)
    if work.grade is None:
        raise Http404("There is no grade.")
    work.grade.delete()
    _record(
        actor,
        Action.GRADE_REMOVED,
        work,
        old=_describe(work.grade.points, assignment),
        details="Already released" if work.grade.released_at else "",
    )


@transaction.atomic
def release_grades(actor, course_id, item_id):
    """Show students every grade given so far. Returns how many were released."""
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    grades = list(
        assignment.grades.filter(released_at=None).select_related("enrolment__user")
    )
    assignment.grades.filter(pk__in=[grade.pk for grade in grades]).update(
        released_at=timezone.now()
    )
    audit.record_all(
        audit.build(
            actor,
            Action.GRADE_RELEASED,
            subject=grade.enrolment.user,
            course=course,
            item=assignment.item.title,
            new=_describe(grade.points, assignment),
        )
        for grade in grades
    )
    for notify in grades_released:
        notify(assignment, grades)
    return len(grades)


def _describe(points, assignment):
    return f"{points:.2f} of {assignment.max_points}"


def _record(actor, action, work, **values):
    audit.record(
        actor,
        action,
        subject=work.enrolment.user,
        course=work.assignment.item.section.course,
        item=work.assignment.item.title,
        **values,
    )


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


@dataclass(frozen=True)
class Column:
    """An assignment or a quiz in the gradebook."""

    work: Assignment | Quiz
    is_quiz: bool
    category: GradeCategory | None

    @property
    def item(self):
        return self.work.item

    @property
    def is_visible(self):
        return self.item.is_visible and self.item.section.is_visible


@dataclass(frozen=True)
class Cell:
    """What one student has for one column. `points` is None if there is nothing
    yet. Assignments also have a `grade`, which may not be released."""

    column: Column
    points: Decimal | int | None
    grade: Grade | None = None

    @property
    def counts(self):
        """Only what the student can see, so that both see the same total."""
        is_shown = self.column.is_quiz or (self.grade and self.grade.released_at)
        return bool(self.points is not None and is_shown and self.column.is_visible)


def get_own_grades(actor, course_id):
    """The student's quiz scores and released grades, for what they can see."""
    course, access = require_view(actor, course_id)
    if access.role != STUDENT:
        raise PermissionDenied("Only a student of this course has grades.")
    categories = list_categories(course)
    columns = [column for column in _list_columns(course, categories) if column.is_visible]
    # The student may have been unenrolled since the check.
    enrolment = get_object_or_404(course.enrolments, user_id=actor.pk, is_active=True)
    cells = _get_cells(columns, [enrolment], Q(released_at__isnull=False))[enrolment]
    return {
        "cells": cells,
        "total": _get_total(cells, categories),
        "categories": _get_category_totals(cells, categories),
    }


def get_gradebook(actor, course_id):
    """Every student by every assignment and quiz. Former students are included
    if they have work or grades."""
    course, _ = require_manage(actor, course_id)
    categories = list_categories(course)
    columns = _list_columns(course, categories)
    with_work = Q()
    for model in (Submission, Attempt, Grade):
        work = model.objects.filter(enrolment__course=course)
        with_work |= Q(pk__in=work.values("enrolment_id"))
    enrolments = (
        course.enrolments.filter(role=STUDENT)
        .filter(Q(is_active=True) | with_work)
        .select_related("user")
        .order_by("user__name", "pk")
    )
    rows = [
        {"enrolment": enrolment, "cells": cells, "total": _get_total(cells, categories)}
        for enrolment, cells in _get_cells(columns, enrolments, Q()).items()
    ]
    left_out = [column for column in columns if categories and not column.category]
    return {"columns": columns, "rows": rows, "categories": categories, "left_out": left_out}


def _list_columns(course, categories):
    """In the order of the course page."""
    by_item = {}
    if categories:
        by_pk = {category.pk: category for category in categories}
        by_item = {
            row.item_id: by_pk.get(row.category_id)
            for row in CategorisedItem.objects.filter(category__in=categories)
        }
    assignments = Assignment.objects.filter(item__section__course=course).select_related(
        "item__section"
    )
    columns = [
        *(Column(work, False, by_item.get(work.item_id)) for work in assignments),
        *(Column(work, True, by_item.get(work.item_id)) for work in list_course_quizzes(course)),
    ]
    return sorted(columns, key=lambda column: (column.item.section.position, column.item.position))


def _get_cells(columns, enrolments, which_grades):
    """The cells of each enrolment, in the order of the columns."""
    enrolments = list(enrolments)
    grades = {
        (grade.enrolment_id, grade.assignment_id): grade
        for grade in Grade.objects.filter(which_grades, enrolment__in=enrolments)
    }
    quizzes = [column.work for column in columns if column.is_quiz]
    results = get_course_results(quizzes, enrolments)

    def get_cell(enrolment, column):
        key = enrolment.pk, column.work.pk
        if column.is_quiz:
            return Cell(column, results.get(key))
        grade = grades.get(key)
        return Cell(column, grade.points if grade else None, grade)

    return {
        enrolment: [get_cell(enrolment, column) for column in columns]
        for enrolment in enrolments
    }


def _get_total(cells, categories):
    if not categories:
        return _add_up(cells)
    return calculate_weighted_total(
        (category.weight, total) for category, total in _get_category_totals(cells, categories)
    )


def _get_category_totals(cells, categories):
    return [
        (category, _add_up(cell for cell in cells if cell.column.category == category))
        for category in categories
    ]


def _add_up(cells):
    return calculate_total(
        (cell.points, cell.column.work.max_points) for cell in cells if cell.counts
    )


# Weights


class WeightsChanged(ValidationError):
    """Someone else changed the weights after the teacher opened the page."""

    def __init__(self):
        super().__init__(
            "Nothing was saved, because someone changed the weights or categories after "
            "you opened this page. It now shows them as they are."
        )


@dataclass(frozen=True)
class Weighting:
    categories: list[GradeCategory]
    columns: list[Column]

    @property
    def version(self):
        """Identifies the weights and categories that were shown."""
        shown = (
            [(category.pk, category.name, category.weight) for category in self.categories],
            sorted((c.item.pk, c.category.pk) for c in self.columns if c.category),
        )
        return sha256(repr(shown).encode()).hexdigest()


def list_categories(course):
    """The caller must have checked that the actor may see the course's grades."""
    return list(course.grade_categories.order_by("pk"))


def get_weighting(actor, course_id):
    course, _ = require_manage(actor, course_id)
    return _find_weighting(course)


def _find_weighting(course):
    categories = list_categories(course)
    return Weighting(categories, _list_columns(course, categories))


@transaction.atomic
def save_weights(actor, course_id, rows, *, seen_version):
    """`rows` holds a name and a weight, or None to remove the category, for each
    present category in order, and after those the new ones."""
    course, _ = require_change(actor, course_id)
    weighting = _find_weighting(course)
    present = weighting.categories
    current = [(category.name, category.weight) for category in present]
    wanted = [row for row in rows if row]
    if seen_version != weighting.version:
        # A double click is not someone else's change.
        if wanted == current:
            return
        raise WeightsChanged
    rows = list(rows) + [None] * (len(present) - len(rows))
    # By position, because a removed category's name and weight can be given to another.
    if rows[: len(present)] == current and not any(rows[len(present) :]):
        return
    check_weights(wanted)
    old = ", ".join(map(str, present))
    removed = [category for category, row in zip(present, rows, strict=False) if not row]
    entries = [
        _build_category_entry(actor, course, column, None)
        for column in weighting.columns
        if column.category in removed
    ]
    for category, row in zip(present, rows, strict=False):
        if row:
            category.name, category.weight = row
            category.save(update_fields=["name", "weight"])
        else:
            category.delete()  # its items are then without a category
    GradeCategory.objects.bulk_create(
        GradeCategory(course=course, name=row[0], weight=row[1])
        for row in rows[len(present) :]
        if row
    )
    new = ", ".join(map(str, list_categories(course)))
    changed = audit.build(actor, Action.WEIGHTS_CHANGED, course=course, old=old, new=new)
    audit.record_all([changed, *entries])


def copy_weights(copy):
    """Part of copying a course, which has checked permissions."""
    categories = {
        category.pk: duplicate(category, course_id=copy.target.pk)
        for category in copy.source.grade_categories.order_by("pk")
    }
    GradeCategory.objects.bulk_create(categories.values())
    CategorisedItem.objects.bulk_create(
        CategorisedItem(item=copy.items[row.item_id], category=categories[row.category_id])
        for row in CategorisedItem.objects.filter(item__in=copy.items)
    )


@transaction.atomic
def save_item_categories(actor, course_id, wanted, *, seen_version):
    """`wanted` maps item IDs to category IDs, or to None for no category."""
    course, _ = require_change(actor, course_id)
    weighting = _find_weighting(course)
    changes = [
        (column, wanted[column.item.pk])
        for column in weighting.columns
        if column.item.pk in wanted
        and wanted[column.item.pk] != (column.category.pk if column.category else None)
    ]
    if not changes:
        return
    categories = {category.pk: category for category in weighting.categories}
    if seen_version != weighting.version or any(
        pk is not None and pk not in categories for _, pk in changes
    ):
        raise WeightsChanged
    for column, pk in changes:
        if pk is None:
            CategorisedItem.objects.filter(item=column.item).delete()
        else:
            CategorisedItem.objects.update_or_create(
                item=column.item, defaults={"category": categories[pk]}
            )
    audit.record_all(
        _build_category_entry(actor, course, column, categories.get(pk))
        for column, pk in changes
    )


def _build_category_entry(actor, course, column, category):
    return audit.build(
        actor,
        Action.CATEGORY_CHANGED,
        course=course,
        item=column.item.title,
        old=column.category.name if column.category else "",
        new=category.name if category else "",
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
