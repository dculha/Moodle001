"""Use cases: permission checks and transactions live here."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from courses import content
from courses.copying import duplicate
from courses.models import CourseItem, ItemType
from courses.policy import require_change, require_manage, require_student, require_view
from courses.rules import STUDENT
from files.services import delete_file, file_transaction
from identity.editing import check_version

from .hooks import grading, is_graded
from .models import Assignment, Submission
from .rules import check_can_submit, check_late_warning, get_status

# Assignments. They are identified by their course item.


def get_assignment(actor, course_id, item_id):
    """Return an assignment, or "not found" if it is hidden from the actor."""
    item = content.get_item(actor, course_id, item_id)
    return get_object_or_404(
        Assignment.objects.select_related("item__section__course"), item=item
    )


@transaction.atomic
def add_assignment(actor, course_id, *, section_id, title, is_visible, **details):
    course, _ = require_change(actor, course_id)
    item = CourseItem(type=ItemType.ASSIGNMENT)
    content.place_item(
        course, item, section_id=section_id, title=title, is_visible=is_visible
    )
    item.save()
    return Assignment.objects.create(item=item, **details)


def get_assignment_values(assignment):
    """What the form for editing shows, by field name."""
    return content.get_place_values(assignment.item) | {
        "instructions": assignment.instructions,
        "due_at": assignment.due_at,
        "max_points": assignment.max_points,
        "accepts_late": assignment.accepts_late,
    }


@transaction.atomic
def update_assignment(
    actor,
    course_id,
    item_id,
    *,
    section_id,
    title,
    is_visible,
    instructions,
    due_at,
    max_points,
    accepts_late,
    form_version=None,
):
    course, _ = require_change(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    check_version(
        form_version,
        current=get_assignment_values(assignment),
        wanted={
            "title": title,
            "is_visible": is_visible,
            "section": section_id,
            "instructions": instructions,
            "due_at": due_at,
            "max_points": max_points,
            "accepts_late": accepts_late,
        },
    )
    grading.check_max_points(assignment, max_points)
    content.place_item(
        course, assignment.item, section_id=section_id, title=title, is_visible=is_visible
    )
    assignment.item.save()
    assignment.instructions = instructions
    assignment.due_at = due_at
    old_max_points, assignment.max_points = assignment.max_points, max_points
    assignment.accepts_late = accepts_late
    assignment.save()
    if max_points != old_max_points and (count := len(grading.get_grades(assignment))):
        audit.record(
            actor,
            Action.MAX_POINTS_CHANGED,
            course=course,
            item=title,
            old=str(old_max_points),
            new=str(max_points),
            details=f"{count} grade{'' if count == 1 else 's'} affected",
        )
    return assignment


def copy_assignments(copy):
    """Part of copying a course, which has checked permissions."""
    Assignment.objects.bulk_create(
        duplicate(
            assignment,
            item_id=copy.items[assignment.item_id].pk,
            due_at=copy.move_date(assignment.due_at),
        )
        for assignment in Assignment.objects.filter(item__in=copy.items)
    )


# Handing in work


def get_own_submission(actor, course_id, item_id):
    """The actor's own submission, or None."""
    assignment = get_assignment(actor, course_id, item_id)
    return (
        assignment.submissions.filter(enrolment__user_id=actor.pk, enrolment__is_active=True)
        .select_related("file")
        .first()
    )


def check_submission_allowed(actor, course_id, item_id, *, now=None, lock=False):
    """Return the assignment and the actor's enrolment if they may submit now."""
    course, _ = require_student(actor, course_id, lock=lock)
    assignment = get_assignment(actor, course_id, item_id)
    enrolment = course.enrolments.get(user_id=actor.pk, is_active=True)
    check_can_submit(
        now=now or timezone.now(),
        due_at=assignment.due_at,
        accepts_late=assignment.accepts_late,
        is_graded=is_graded(assignment, enrolment),
    )
    return assignment, enrolment


def submit(
    actor, course_id, item_id, *, text, file=None, remove_file=False, late_warned=False
):
    """Hand in work, or overwrite what was handed in before. Without a new file
    the earlier one is kept, unless `remove_file` is set. `late_warned` says that
    the student was warned that the work will be late."""
    now = timezone.now()
    assignment, _ = check_submission_allowed(actor, course_id, item_id, now=now)
    check_late_warning(now=now, due_at=assignment.due_at, late_warned=late_warned)
    with file_transaction() as store:
        # Write the file first, so that the course is locked only briefly.
        try:
            new_file = store(file) if file else None
        except ValidationError as error:
            raise ValidationError({"file": error.messages}) from None
        # Check again: anything may have changed before the lock was acquired.
        assignment, enrolment = check_submission_allowed(
            actor, course_id, item_id, now=now, lock=True
        )
        check_late_warning(now=now, due_at=assignment.due_at, late_warned=late_warned)
        submission = assignment.submissions.filter(enrolment=enrolment).first() or Submission(
            assignment=assignment, enrolment=enrolment
        )
        old_file = submission.file
        if new_file or remove_file:
            submission.file = new_file
        submission.text = text
        if not submission.text.strip() and submission.file is None:
            raise ValidationError("Enter some text or choose a file.")
        submission.submitted_at = now
        submission.save()
        if old_file and old_file != submission.file:
            delete_file(old_file)
    return submission


# Reading work


def list_student_work(actor, course_id, item_id):
    """One row for each student, and for each former student with work or a grade."""
    course, _ = require_manage(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    submissions = {
        submission.enrolment_id: submission
        for submission in assignment.submissions.select_related("file")
    }
    grades = grading.get_grades(assignment)
    enrolments = (
        course.enrolments.filter(role=STUDENT)
        .filter(Q(is_active=True) | Q(pk__in=submissions) | Q(pk__in=grades))
        .select_related("user")
        .order_by("user__name", "pk")
    )
    now = timezone.now()
    rows = []
    for enrolment in enrolments:
        submission = submissions.get(enrolment.pk)
        submitted_at = submission.submitted_at if submission else None
        rows.append(
            {
                "enrolment": enrolment,
                "submission": submission,
                "grade": grades.get(enrolment.pk),
                "status": get_status(submitted_at, assignment.due_at, now),
            }
        )
    return rows


def get_submission(actor, course_id, item_id, submission_id):
    """For the course's teachers, admins and the student who submitted it.
    Everyone else gets "not found"."""
    _, access = require_view(actor, course_id)
    assignment = get_assignment(actor, course_id, item_id)
    submission = get_object_or_404(
        assignment.submissions.select_related("enrolment__user", "file"), pk=submission_id
    )
    if not access.can_manage and submission.enrolment.user_id != actor.pk:
        raise Http404("Submission not found.")
    return submission
