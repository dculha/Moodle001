from django.apps import AppConfig


class QuizzesConfig(AppConfig):
    name = "quizzes"

    def ready(self):
        from courses.hooks import ItemPages, external_item_pages
        from courses.models import ItemType

        external_item_pages[ItemType.QUIZ] = ItemPages(
            create="quiz_create", detail="quiz_detail", edit="quiz_edit"
        )
