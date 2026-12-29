from django.urls import path

from . import views
from .models import Role

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/<int:category_id>/", views.category_edit, name="category_edit"),
    path("categories/<int:category_id>/delete/", views.category_delete, name="category_delete"),
    path("courses/", views.course_list, name="course_list"),
    path("courses/new/", views.course_create, name="course_create"),
    path("courses/<int:course_id>/", views.course_detail, name="course_detail"),
    path("courses/<int:course_id>/edit/", views.course_edit, name="course_edit"),
    path(
        "courses/<int:course_id>/archive/",
        views.course_set_archived,
        {"is_archived": True},
        name="course_archive",
    ),
    path(
        "courses/<int:course_id>/unarchive/",
        views.course_set_archived,
        {"is_archived": False},
        name="course_unarchive",
    ),
    path("courses/<int:course_id>/enrol/", views.enrol, name="enrol"),
    path(
        "courses/<int:course_id>/participants/<int:enrolment_id>/unenrol/",
        views.unenrol,
        name="unenrol",
    ),
    path(
        "courses/<int:course_id>/participants/<int:enrolment_id>/make-teacher/",
        views.change_role,
        {"role": Role.TEACHER.value},
        name="make_teacher",
    ),
    path(
        "courses/<int:course_id>/participants/<int:enrolment_id>/make-student/",
        views.change_role,
        {"role": Role.STUDENT.value},
        name="make_student",
    ),
]
