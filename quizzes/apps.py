from django.apps import AppConfig


class QuizzesConfig(AppConfig):
    name = "quizzes"

    def ready(self):
        from courses.hooks import ItemPages, external_item_pages, has_work
        from courses.models import ItemType

        from .models import Attempt

        external_item_pages[ItemType.QUIZ] = ItemPages(
            create="quiz_create", detail="quiz_detail", edit="quiz_edit"
        )
        has_work.register(
            lambda enrolment: Attempt.objects.filter(enrolment=enrolment).exists()
        )
