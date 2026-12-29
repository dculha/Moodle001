"""Where grading plugs in, so that assignments never depends on it."""

from courses.hooks import AnyCheck

# is_graded(assignment, enrolment): graded work can no longer be replaced.
is_graded = AnyCheck()
