from django.conf import settings
from django.db import models

from assignments.models import Assignment
from courses.models import Enrolment


class Grade(models.Model):
    """Does not need a submission, so missing or offline work can be graded.
    The student sees nothing of it until it is released."""

    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="grades")
    enrolment = models.ForeignKey(Enrolment, on_delete=models.PROTECT, related_name="grades")
    points = models.DecimalField(max_digits=6, decimal_places=2)
    feedback = models.TextField(blank=True)
    grader = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="grades_given"
    )
    graded_at = models.DateTimeField()
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "enrolment"], name="one_grade_per_student"
            ),
            models.CheckConstraint(
                condition=models.Q(points__gte=0), name="grade_points_not_negative"
            ),
        ]

    def __str__(self):
        return f"{self.enrolment.user} for {self.assignment}"
