from django.db import models

from courses.models import CourseItem, Enrolment


class Tick(models.Model):
    """A student marked an item as done. Assignments and quizzes have none: whether
    they are done follows from the student's work."""

    enrolment = models.ForeignKey(Enrolment, on_delete=models.PROTECT, related_name="ticks")
    item = models.ForeignKey(CourseItem, on_delete=models.CASCADE, related_name="ticks")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enrolment", "item"], name="one_tick_per_student_and_item"
            ),
        ]

    def __str__(self):
        return f"{self.enrolment.user} did {self.item}"
