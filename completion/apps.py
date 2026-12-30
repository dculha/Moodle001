from django.apps import AppConfig


class CompletionConfig(AppConfig):
    name = "completion"

    def ready(self):
        from courses.hooks import Panel, course_panels, dashboard_notes, item_panels

        from . import services

        course_panels.append(Panel("completion/course_panel.html", services.get_own_progress))
        item_panels.append(Panel("completion/item_panel.html", services.get_own_items))
        dashboard_notes.append(services.get_dashboard_progress)
