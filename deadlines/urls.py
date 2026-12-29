from django.urls import path

from . import views

urlpatterns = [
    path("deadlines/", views.deadlines, name="deadlines"),
    path("deadlines/past/", views.past_deadlines, name="past_deadlines"),
]
