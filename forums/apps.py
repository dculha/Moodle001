from django.apps import AppConfig


class ForumsConfig(AppConfig):
    name = "forums"

    def ready(self):
        from courses.hooks import CourseLink, course_links

        from . import services

        course_links.append(CourseLink("Forum", "forum", is_shown=services.can_open_forum))
