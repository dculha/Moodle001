from django.contrib.auth.decorators import login_not_required
from django.urls import include, path
from django.views.generic import TemplateView

urlpatterns = [
    path("", login_not_required(TemplateView.as_view(template_name="home.html")), name="home"),
    path("", include("identity.urls")),
    path("", include("courses.urls")),
    path("", include("announcements.urls")),
    path("", include("forums.urls")),
    path("", include("assignments.urls")),
    path("", include("quizzes.urls")),
    path("", include("grading.urls")),
    path("", include("deadlines.urls")),
    path("", include("completion.urls")),
    path("", include("notifications.urls")),
]
