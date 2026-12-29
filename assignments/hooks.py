"""Where grading plugs in, so that assignments never depends on it."""

from collections.abc import Callable
from dataclasses import dataclass

from courses.hooks import AnyCheck

# is_graded(assignment, enrolment): graded work can no longer be replaced.
is_graded = AnyCheck()


@dataclass
class Grading:
    """What the assignment pages need to know. Grading fills it in at startup."""

    # get_grades(assignment): every grade by enrolment ID, for teachers only.
    get_grades: Callable = lambda assignment: {}
    # get_own_grade(actor, assignment): the student's grade, once released.
    get_own_grade: Callable = lambda actor, assignment: None
    # check_max_points(assignment, max_points): refuse a maximum that is too low.
    check_max_points: Callable = lambda assignment, max_points: None
    # URL names. Both take a course and an item, and grade_page also an enrolment.
    grade_page: str = ""
    release_page: str = ""


grading = Grading()
