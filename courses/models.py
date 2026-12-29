from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from files.models import StoredFile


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
    archived_at = models.DateTimeField(
        null=True, blank=True, help_text="Unknown for courses archived before this was kept."
    )
    join_code = models.CharField(
        max_length=10, null=True, blank=True, unique=True, help_text="Empty when turned off."
    )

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
    joined_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The first time. Unknown for enrolments from before this was kept.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "course"], name="one_enrolment_per_course"),
            models.CheckConstraint(
                condition=models.Q(role__in=["teacher", "student"]), name="enrolment_role_valid"
            ),
        ]

    def __str__(self):
        return f"{self.user} in {self.course} ({self.role})"


class Section(models.Model):
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="sections")
    title = models.CharField(max_length=200)
    position = models.PositiveIntegerField()
    is_visible = models.BooleanField(default=True)

    class Meta:
        constraints = [
            # Checked at commit, so two sections can swap places.
            models.UniqueConstraint(
                fields=["course", "position"],
                name="section_position_unique",
                deferrable=models.Deferrable.DEFERRED,
            ),
        ]

    def __str__(self):
        return self.title


class ItemType(models.TextChoices):
    PAGE = "page", "Page"
    FILE = "file", "File"
    LINK = "link", "Link"
    VIDEO = "video", "Video"
    ASSIGNMENT = "assignment", "Assignment"  # details are in the assignments app
    QUIZ = "quiz", "Quiz"  # details are in the quizzes app


class CourseItem(models.Model):
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="items")
    type = models.CharField(max_length=10, choices=ItemType)
    title = models.CharField(max_length=200)
    position = models.PositiveIntegerField()
    is_visible = models.BooleanField(default=True)
    text = models.TextField(blank=True, help_text="Markdown, for pages.")
    url = models.URLField(max_length=2000, blank=True, help_text="For links and videos.")
    file = models.OneToOneField(StoredFile, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["section", "position"],
                name="item_position_unique",
                deferrable=models.Deferrable.DEFERRED,
            ),
            models.CheckConstraint(
                condition=models.Q(type="file", file__isnull=False)
                | (~models.Q(type="file") & models.Q(file__isnull=True)),
                name="only_file_items_have_a_file",
            ),
        ]

    def __str__(self):
        return self.title
