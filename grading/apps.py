from django.apps import AppConfig


class GradingConfig(AppConfig):
    name = "grading"

    def ready(self):
        from assignments.hooks import grading, is_graded
        from courses.hooks import CourseLink, course_copied, course_links, has_work

        from . import services
        from .models import Grade

        has_work.register(lambda enrolment: Grade.objects.filter(enrolment=enrolment).exists())
        is_graded.register(
            lambda assignment, enrolment: Grade.objects.filter(
                assignment=assignment, enrolment=enrolment
            ).exists()
        )
        course_copied.append(services.copy_weights)
        course_links.append(CourseLink("Grades", "course_grades"))
        grading.get_grades = services.get_grades
        grading.get_own_grade = services.get_own_grade
        grading.check_max_points = services.check_max_points
        grading.grade_page = "grade"
        grading.release_page = "release_grades"
