from django.conf import settings
from django.db import models

from courses.models import Course


class Announcement(models.Model):
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="announcements")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="announcements"
    )
    title = models.CharField(max_length=200)
    text = models.TextField(help_text="Markdown.")
    created_at = models.DateTimeField()
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["course", "-created_at"], name="announcement_latest")]

    def __str__(self):
        return self.title
