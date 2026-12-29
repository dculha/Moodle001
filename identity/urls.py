from django.contrib.auth import views as auth_views
from django.contrib.messages.views import SuccessMessageMixin
from django.urls import path, reverse_lazy

from . import forms, views


class PasswordChangeView(SuccessMessageMixin, auth_views.PasswordChangeView):
    form_class = forms.PasswordChangeForm
    template_name = "identity/password_change.html"
    success_url = reverse_lazy("profile")
    success_message = "Your password was changed."


class PasswordResetConfirmView(SuccessMessageMixin, auth_views.PasswordResetConfirmView):
    """Used by both password reset and new account links."""

    form_class = forms.SetPasswordForm
    template_name = "identity/password_reset_confirm.html"
    success_url = reverse_lazy("login")
    success_message = "Your password was set. You can now sign in."


urlpatterns = [
    path(
        "sign-in/",
        auth_views.LoginView.as_view(
            template_name="identity/sign_in.html",
            authentication_form=forms.SignInForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("sign-out/", auth_views.LogoutView.as_view(), name="logout"),
    path("profile/", views.profile, name="profile"),
    path("profile/password/", PasswordChangeView.as_view(), name="password_change"),
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(
            form_class=forms.PasswordResetForm,
            template_name="identity/password_reset.html",
            email_template_name="identity/email/password_reset.txt",
            subject_template_name="identity/email/password_reset_subject.txt",
        ),
        name="password_reset",
    ),
    path(
        "password-reset/sent/",
        auth_views.PasswordResetDoneView.as_view(template_name="identity/password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "password-reset/<uidb64>/<token>/",
        PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("users/", views.user_list, name="user_list"),
    path("users/new/", views.user_create, name="user_create"),
    path("users/<int:user_id>/", views.user_edit, name="user_edit"),
    path(
        "users/<int:user_id>/suspend/",
        views.user_set_active,
        {"is_active": False},
        name="user_suspend",
    ),
    path(
        "users/<int:user_id>/reactivate/",
        views.user_set_active,
        {"is_active": True},
        name="user_reactivate",
    ),
]
