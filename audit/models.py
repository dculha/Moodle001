from django.conf import settings
from django.db import models


class Action(models.TextChoices):
    COURSE_COPIED = "course-copied", "Course copied"
    GRADE_GIVEN = "grade-given", "Grade given"
    GRADE_CHANGED = "grade-changed", "Grade changed"
    GRADE_RELEASED = "grade-released", "Grade released"
    GRADE_REMOVED = "grade-removed", "Grade removed"
    MAX_POINTS_CHANGED = "max-points-changed", "Maximum grade changed"
    WEIGHTS_CHANGED = "weights-changed", "Grade weights changed"
    CATEGORY_CHANGED = "category-changed", "Grade category changed"
    QUESTION_CORRECTED = "question-corrected", "Quiz question corrected"
    POST_DELETED = "post-deleted", "Forum reply deleted"
    DISCUSSION_DELETED = "discussion-deleted", "Forum discussion deleted"
    ENROLLED = "enrolled", "Enrolled"
    ENROLLED_AGAIN = "enrolled-again", "Enrolled again"
    UNENROLLED = "unenrolled", "Unenrolled"
    ROLE_CHANGED = "role-changed", "Course role changed"
    ADMIN_GIVEN = "admin-given", "Administrator role given"
    ADMIN_REMOVED = "admin-removed", "Administrator role removed"
    SUSPENDED = "suspended", "Account suspended"
    REACTIVATED = "reactivated", "Account reactivated"


class Entry(models.Model):
    """One change, as it was at the time. Never edited or deleted.

    Names are copied, so that later renames do not alter history. The course is
    only a number and a name, because this module does not depend on courses."""

    created_at = models.DateTimeField()
    action = models.CharField(max_length=20, choices=Action)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="log_entries_made"
    )
    actor_name = models.CharField(max_length=150)
    subject = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="log_entries_about",
    )
    subject_name = models.CharField(max_length=150, blank=True)
    course_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    course_name = models.CharField(max_length=250, blank=True)
    item_name = models.CharField(max_length=200, blank=True)
    old = models.TextField(blank=True)
    new = models.TextField(blank=True)
    details = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "entries"

    def __str__(self):
        return f"{self.get_action_display()} by {self.actor_name}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise TypeError("Log entries are never changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Log entries are never deleted.")
