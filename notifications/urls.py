from django.urls import path

from . import views

urlpatterns = [
    path("profile/notifications/", views.notification_settings, name="notification_settings"),
]
