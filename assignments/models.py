from django.db import models

from courses.models import CourseItem, Enrolment
from files.models import StoredFile

from .rules import is_late


class Assignment(models.Model):
    """The details of an assignment-type CourseItem, which holds the title,
    position and visibility."""

    item = models.OneToOneField(CourseItem, on_delete=models.CASCADE, related_name="assignment")
    instructions = models.TextField(blank=True, help_text="Markdown.")
    due_at = models.DateTimeField()
    max_points = models.PositiveIntegerField()
    accepts_late = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_points__gte=1), name="assignment_max_points_positive"
            ),
        ]

    def __str__(self):
        return self.item.title


class Submission(models.Model):
    """PROTECT keeps an assignment with student work from being deleted."""

    assignment = models.ForeignKey(
        Assignment, on_delete=models.PROTECT, related_name="submissions"
    )
    enrolment = models.ForeignKey(
        Enrolment, on_delete=models.PROTECT, related_name="submissions"
    )
    text = models.TextField(blank=True)
    file = models.OneToOneField(StoredFile, on_delete=models.PROTECT, null=True, blank=True)
    submitted_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "enrolment"], name="one_submission_per_student"
            ),
            models.CheckConstraint(
                condition=~models.Q(text="") | models.Q(file__isnull=False),
                name="submission_not_empty",
            ),
        ]

    def __str__(self):
        return f"{self.enrolment.user} for {self.assignment}"

    @property
    def is_late(self):
        """Follows the current due date, so an extension clears it."""
        return is_late(self.submitted_at, self.assignment.due_at)
