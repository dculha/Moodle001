from django.conf import settings
from django.db import models

from assignments.models import Assignment
from courses.models import Course, CourseItem, Enrolment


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


class GradeCategory(models.Model):
    """A part of the course total, such as "Exams 60%". Without any, the total is
    not weighted. The services keep the names in a course unique and the weights
    at a sum of 100, because both hold only once all changes are saved."""

    course = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="grade_categories"
    )
    name = models.CharField(max_length=50)
    weight = models.PositiveSmallIntegerField()

    class Meta:
        verbose_name_plural = "grade categories"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(weight__gte=1, weight__lte=100), name="weight_is_percentage"
            ),
        ]

    def __str__(self):
        return f"{self.name} {self.weight}%"


class CategorisedItem(models.Model):
    """The grade category of an assignment or quiz. Items without one have no row."""

    item = models.OneToOneField(
        CourseItem, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    category = models.ForeignKey(GradeCategory, on_delete=models.CASCADE, related_name="+")
