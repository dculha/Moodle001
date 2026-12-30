from django.conf import settings
from django.db import models

from courses.models import Course


class Forum(models.Model):
    """Whether a course's forum is on. Without a row it is off."""

    course = models.OneToOneField(
        Course, on_delete=models.CASCADE, primary_key=True, related_name="forum"
    )
    is_on = models.BooleanField(default=True)

    def __str__(self):
        return f"Forum of {self.course}"


class Discussion(models.Model):
    """The words and the author are in its opening post."""

    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="discussions")
    title = models.CharField(max_length=200)
    is_pinned = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False, help_text="Whether it refuses replies.")

    def __str__(self):
        return self.title


class Post(models.Model):
    discussion = models.ForeignKey(Discussion, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="forum_posts"
    )
    text = models.TextField(blank=True, help_text="Markdown.")
    created_at = models.DateTimeField()
    edited_at = models.DateTimeField(null=True, blank=True)
    is_opening = models.BooleanField(default=False)
    is_deleted = models.BooleanField(
        default=False, help_text="Replies only. Keeps the place, but not the text."
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["discussion"],
                condition=models.Q(is_opening=True),
                name="one_opening_post_per_discussion",
            ),
            models.CheckConstraint(
                condition=models.Q(is_deleted=False) | models.Q(is_opening=False, text=""),
                name="deleted_post_is_empty_reply",
            ),
        ]

    def __str__(self):
        return f"{self.author} in {self.discussion}"
