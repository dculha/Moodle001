from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class Category(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), name="category_name_case_insensitive"),
        ]

    def __str__(self):
        return self.name


class Course(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="courses")
    code = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_visible = models.BooleanField(default=False, help_text="Whether students can open it.")
    is_archived = models.BooleanField(default=False, help_text="Archived courses are read-only.")

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("code"), name="course_code_case_insensitive"),
        ]

    def __str__(self):
        return f"{self.code} {self.title}"


class Role(models.TextChoices):
    TEACHER = "teacher", "Teacher"
    STUDENT = "student", "Student"


class Enrolment(models.Model):
    """Never deleted: unenrolling makes it inactive, which keeps the user's work."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="enrolments"
    )
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="enrolments")
    role = models.CharField(max_length=10, choices=Role)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "course"], name="one_enrolment_per_course"),
            models.CheckConstraint(
                condition=models.Q(role__in=["teacher", "student"]), name="enrolment_role_valid"
            ),
        ]

    def __str__(self):
        return f"{self.user} in {self.course} ({self.role})"
