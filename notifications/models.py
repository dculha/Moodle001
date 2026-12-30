from django.conf import settings
from django.db import models

from announcements.models import Announcement
from courses.models import Enrolment
from grading.models import Grade


class NotificationSettings(models.Model):
    """Which emails a user gets. Without a row, all of them."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="notification_settings",
    )
    grades = models.BooleanField(default=True)
    announcements = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "notification settings"

    def __str__(self):
        return f"Notification settings of {self.user}"


class Notification(models.Model):
    """An email that waits for the `send_emails` command. It disappears together
    with the announcement or grade that it is about."""

    enrolment = models.ForeignKey(Enrolment, on_delete=models.CASCADE, related_name="+")
    announcement = models.ForeignKey(
        Announcement, on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    grade = models.ForeignKey(
        Grade, on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField()
    send_after = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(announcement__isnull=True, grade__isnull=False)
                | models.Q(announcement__isnull=False, grade__isnull=True),
                name="notification_is_about_one_thing",
            ),
        ]

    def __str__(self):
        return f"To {self.enrolment.user} about {self.announcement or self.grade}"
