"""Collects due dates from the modules that own them. Stores nothing."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from assignments.models import Assignment, Submission
from courses.models import Course, CourseItem, Role
from courses.services import list_own_enrolments
from grading.models import Grade
from quizzes.models import Attempt, Question, Quiz

from .rules import Status, get_assignment_status, get_quiz_status, is_overdue

ON_DASHBOARD = 5
SOON = timedelta(days=14)


@dataclass(frozen=True)
class Deadline:
    """`status` is None for teachers."""

    item: CourseItem
    due_at: datetime
    is_quiz: bool
    is_overdue: bool
    status: Status | None

    @property
    def course(self) -> Course:
        return self.item.section.course

    @property
    def day(self):
        return timezone.localdate(self.due_at)

    @property
    def is_hidden(self):
        """From students; only teachers get such deadlines."""
        return not (
            self.course.is_visible and self.item.section.is_visible and self.item.is_visible
        )


def _list_deadlines(actor, now):
    """All deadlines of the actor's courses that are not archived, soonest first.
    Students get only what they can open."""
    enrolments = list(list_own_enrolments(actor).filter(course__is_archived=False))
    if not enrolments:
        return []
    student_enrolments = [e for e in enrolments if e.role == Role.STUDENT]
    taking = {enrolment.course_id for enrolment in student_enrolments}
    teaching = {enrolment.course_id for enrolment in enrolments} - taking
    can_open = Q(item__section__course__in=teaching) | Q(
        item__section__course__in=taking, item__section__is_visible=True, item__is_visible=True
    )

    def get_done(model, field):
        """IDs of the assignments or quizzes for which the student has one."""
        rows = model.objects.filter(enrolment__in=student_enrolments)
        return set(rows.values_list(field, flat=True))

    submitted = get_done(Submission, "assignment_id")
    graded = get_done(Grade, "assignment_id")
    taken = get_done(Attempt, "quiz_id")
    deadlines = []

    def add(work, *, status, is_quiz, accepts_late):
        status = status if work.item.section.course_id in taking else None
        overdue = is_overdue(
            now=now, due_at=work.due_at, accepts_late=accepts_late, status=status
        )
        deadlines.append(Deadline(work.item, work.due_at, is_quiz, overdue, status))

    for assignment in Assignment.objects.filter(can_open).select_related(
        "item__section__course"
    ):
        status = get_assignment_status(
            is_submitted=assignment.pk in submitted, is_graded=assignment.pk in graded
        )
        add(assignment, status=status, is_quiz=False, accepts_late=assignment.accepts_late)
    has_questions = Exists(Question.objects.filter(quiz=OuterRef("pk")))
    for quiz in (
        Quiz.objects.filter(can_open)
        .select_related("item__section__course")
        .annotate(has_questions=has_questions)
    ):
        status = get_quiz_status(
            is_taken=quiz.pk in taken, has_questions=quiz.has_questions
        )
        add(quiz, status=status, is_quiz=True, accepts_late=False)
    return sorted(deadlines, key=lambda deadline: (deadline.due_at, deadline.item.pk))


def list_upcoming(actor):
    """Return what is overdue and what is still to come, both oldest first."""
    now = timezone.now()
    deadlines = _list_deadlines(actor, now)
    return (
        [deadline for deadline in deadlines if deadline.is_overdue],
        [deadline for deadline in deadlines if deadline.due_at >= now],
    )


def list_past(actor):
    """Newest first."""
    now = timezone.now()
    return [d for d in reversed(_list_deadlines(actor, now)) if d.due_at < now]


def get_dashboard_deadlines(actor):
    """The next few deadlines, for students only those that need work. Overdue work
    is only counted, because old work could fill all the places."""
    overdue, upcoming = list_upcoming(actor)
    until = timezone.now() + SOON
    soon = [
        deadline
        for deadline in upcoming
        if deadline.due_at <= until and (deadline.status is None or deadline.status.needs_work)
    ]
    return {"soon": soon[:ON_DASHBOARD], "overdue_count": len(overdue)}
