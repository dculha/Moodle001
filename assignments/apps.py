from django.apps import AppConfig


class AssignmentsConfig(AppConfig):
    name = "assignments"

    def ready(self):
        from courses.hooks import ItemPages, course_copied, external_item_pages, has_work
        from courses.models import ItemType

        from . import services
        from .models import Submission

        external_item_pages[ItemType.ASSIGNMENT] = ItemPages(
            create="assignment_create", detail="assignment_detail", edit="assignment_edit"
        )
        course_copied.append(services.copy_assignments)
        has_work.register(
            lambda enrolment: Submission.objects.filter(enrolment=enrolment).exists()
        )
