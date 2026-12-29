from django.apps import AppConfig


class AnnouncementsConfig(AppConfig):
    name = "announcements"

    def ready(self):
        from courses.hooks import Panel, course_panels, dashboard_panels

        from . import services

        course_panels.append(
            Panel("announcements/course_panel.html", services.list_latest)
        )
        dashboard_panels.append(
            Panel("announcements/dashboard_panel.html", services.list_recent)
        )
