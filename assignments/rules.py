"""Domain rules, testable without a database."""

from django.core.exceptions import ValidationError


def is_late(submitted_at, due_at):
    return submitted_at > due_at


def check_can_submit(*, now, due_at, accepts_late, is_graded):
    """Applies to a first submission and to replacing one."""
    if is_graded:
        raise ValidationError("Your work has been graded, so it can no longer be changed.")
    if is_late(now, due_at) and not accepts_late:
        raise ValidationError("The due date has passed, and late work is not accepted.")


def get_status(submitted_at, due_at, now):
    """What a teacher sees for a student. `submitted_at` is None without a submission."""
    if submitted_at is None:
        return "Missing" if now > due_at else "Not submitted yet"
    return "Late" if is_late(submitted_at, due_at) else "Submitted"
