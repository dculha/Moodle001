from django.urls import path

from . import views

urlpatterns = [
    path("courses/<int:course_id>/progress/", views.course_progress, name="course_progress"),
    path(
        "courses/<int:course_id>/items/<int:item_id>/done/",
        views.item_set_done,
        {"is_done": True},
        name="item_done",
    ),
    path(
        "courses/<int:course_id>/items/<int:item_id>/not-done/",
        views.item_set_done,
        {"is_done": False},
        name="item_not_done",
    ),
]
