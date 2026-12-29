from django.apps import AppConfig


class AssignmentsConfig(AppConfig):
    name = "assignments"

    def ready(self):
        from courses.hooks import ItemPages, external_item_pages, has_work
        from courses.models import ItemType

        from .models import Submission

        external_item_pages[ItemType.ASSIGNMENT] = ItemPages(
            create="assignment_create", detail="assignment_detail", edit="assignment_edit"
        )
        has_work.register(
            lambda enrolment: Submission.objects.filter(enrolment=enrolment).exists()
        )
