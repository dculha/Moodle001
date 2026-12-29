"""Domain rules, testable without a database."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Status:
    """What a student has done. `needs_work` says whether something is left to do
    while the deadline is open."""

    label: str
    needs_work: bool


def get_assignment_status(*, is_submitted, is_graded):
    """A grade settles it, also without a submission. The points stay hidden
    until they are released, but students may know that they were graded."""
    if is_graded:
        return Status("Graded", needs_work=False)
    if is_submitted:
        return Status("Submitted", needs_work=False)
    return Status("Not submitted", needs_work=True)


def get_quiz_status(*, is_taken, has_questions):
    """One attempt is enough, even if more are left."""
    if is_taken:
        return Status("Taken", needs_work=False)
    if not has_questions:
        return Status("No questions yet", needs_work=False)
    return Status("Not taken", needs_work=True)


def is_overdue(*, now, due_at, accepts_late, status):
    """Whether a student missed the deadline but can still hand in work. `status`
    is None for teachers."""
    return now > due_at and accepts_late and status is not None and status.needs_work
