from django.urls import path

from . import views

# An assignment is identified by its course item.
ASSIGNMENT = "courses/<int:course_id>/assignments/<int:item_id>"

urlpatterns = [
    path(
        "courses/<int:course_id>/sections/<int:section_id>/assignments/new/",
        views.assignment_create,
        name="assignment_create",
    ),
    path(f"{ASSIGNMENT}/", views.assignment_detail, name="assignment_detail"),
    path(f"{ASSIGNMENT}/edit/", views.assignment_edit, name="assignment_edit"),
    path(f"{ASSIGNMENT}/submit/", views.submit, name="submit"),
    path(
        f"{ASSIGNMENT}/submissions/<int:submission_id>/",
        views.submission_detail,
        name="submission_detail",
    ),
    path(
        f"{ASSIGNMENT}/submissions/<int:submission_id>/download/",
        views.submission_download,
        name="submission_download",
    ),
]
