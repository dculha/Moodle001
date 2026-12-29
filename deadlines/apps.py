from django.apps import AppConfig


class DeadlinesConfig(AppConfig):
    name = "deadlines"

    def ready(self):
        from courses.hooks import Panel, dashboard_panels

        from . import services

        dashboard_panels.append(
            Panel("deadlines/dashboard_panel.html", services.get_dashboard_deadlines)
        )
