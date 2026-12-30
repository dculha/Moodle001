from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    name = "notifications"

    def ready(self):
        from announcements.hooks import announcement_posted
        from grading.hooks import grades_released
        from identity.hooks import email_queues, profile_panels

        from . import services
        from .forms import SettingsForm

        announcement_posted.append(services.queue_announcement)
        grades_released.append(services.queue_grades)
        email_queues.append(services.handle_next)
        profile_panels.append(
            (
                "notifications/profile_panel.html",
                lambda user: SettingsForm(initial=services.get_settings(user)),
            )
        )
