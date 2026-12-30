from django.urls import path

from . import content_views, log_views, views
from .content import DOWN, UP
from .models import Role

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("join/", views.join, name="join"),
    path("courses/<int:course_id>/join-code/", views.join_code, name="join_code"),
    path("users/import/", views.user_import, name="user_import"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/<int:category_id>/", views.category_edit, name="category_edit"),
    path("categories/<int:category_id>/delete/", views.category_delete, name="category_delete"),
    path("courses/", views.course_list, name="course_list"),
    path("courses/new/", views.course_create, name="course_create"),
    path("courses/<int:course_id>/", views.course_detail, name="course_detail"),
    path("courses/<int:course_id>/edit/", views.course_edit, name="course_edit"),
    path("courses/<int:course_id>/copy/", views.course_copy, name="course_copy"),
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
    path("log/", log_views.full_log, name="full_log"),
    path("courses/<int:course_id>/log/", log_views.course_log, name="course_log"),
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
    path(
        "courses/<int:course_id>/sections/new/",
        content_views.section_create,
        name="section_create",
    ),
    path(
        "courses/<int:course_id>/sections/<int:section_id>/",
        content_views.section_edit,
        name="section_edit",
    ),
    path(
        "courses/<int:course_id>/sections/<int:section_id>/move-up/",
        content_views.section_move,
        {"direction": UP},
        name="section_move_up",
    ),
    path(
        "courses/<int:course_id>/sections/<int:section_id>/move-down/",
        content_views.section_move,
        {"direction": DOWN},
        name="section_move_down",
    ),
    path(
        "courses/<int:course_id>/sections/<int:section_id>/delete/",
        content_views.section_delete,
        name="section_delete",
    ),
    path(
        "courses/<int:course_id>/sections/<int:section_id>/add/<slug:type>/",
        content_views.item_create,
        name="item_create",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/",
        content_views.item_detail,
        name="item_detail",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/download/",
        content_views.item_download,
        name="item_download",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/edit/",
        content_views.item_edit,
        name="item_edit",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/move-up/",
        content_views.item_move,
        {"direction": UP},
        name="item_move_up",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/move-down/",
        content_views.item_move,
        {"direction": DOWN},
        name="item_move_down",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/delete/",
        content_views.item_delete,
        name="item_delete",
    ),
]
