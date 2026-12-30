from django.urls import path

from assignments.urls import ASSIGNMENT

from . import views

urlpatterns = [
    path("courses/<int:course_id>/grades/", views.course_grades, name="course_grades"),
    path("courses/<int:course_id>/grades/export/", views.grades_export, name="grades_export"),
    path("courses/<int:course_id>/grades/weights/", views.grade_weights, name="grade_weights"),
    path(f"{ASSIGNMENT}/grades/release/", views.release_grades, name="release_grades"),
    path(f"{ASSIGNMENT}/grades/<int:enrolment_id>/", views.grade, name="grade"),
    path(
        f"{ASSIGNMENT}/grades/<int:enrolment_id>/remove/",
        views.grade_remove,
        name="grade_remove",
    ),
]
