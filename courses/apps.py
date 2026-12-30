from django.apps import AppConfig


class CoursesConfig(AppConfig):
    name = "courses"

    def ready(self):
        from identity.hooks import user_list_links

        user_list_links.append(("Add many users", "user_import"))
