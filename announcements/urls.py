from django.urls import path

from . import views

LIST = "courses/<int:course_id>/announcements"
ANNOUNCEMENT = f"{LIST}/<int:announcement_id>"

urlpatterns = [
    path(f"{LIST}/", views.announcement_list, name="announcement_list"),
    path(f"{LIST}/new/", views.announcement_create, name="announcement_create"),
    path(f"{ANNOUNCEMENT}/", views.announcement_detail, name="announcement_detail"),
    path(f"{ANNOUNCEMENT}/edit/", views.announcement_edit, name="announcement_edit"),
    path(f"{ANNOUNCEMENT}/delete/", views.announcement_delete, name="announcement_delete"),
]
