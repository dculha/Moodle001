"""Domain rules, testable without a database."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError

# Done once the student has handed something in.
AUTOMATIC_TYPES = {"assignment", "quiz"}


@dataclass(frozen=True)
class Progress:
    done: int
    total: int

    def __str__(self):
        return f"{self.done} of {self.total} done"


def count_progress(are_done):
    """`are_done` says for each item whether it is done."""
    are_done = list(are_done)
    return Progress(done=sum(are_done), total=len(are_done))


def check_can_tick(item_type):
    if item_type in AUTOMATIC_TYPES:
        raise ValidationError(
            "Assignments and quizzes are marked as done when you hand them in."
        )
