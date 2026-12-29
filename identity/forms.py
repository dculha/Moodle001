from django import forms
from django.contrib.auth import forms as auth_forms

from .models import User


class BootstrapMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                css_class = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                css_class = "form-select"
            else:
                css_class = "form-control"
            field.widget.attrs["class"] = css_class


class SignInForm(BootstrapMixin, auth_forms.AuthenticationForm):
    username = auth_forms.UsernameField(
        label="Email", widget=forms.EmailInput(attrs={"autofocus": True})
    )
    # Also shown for suspended users, so it never reveals that an account exists.
    error_messages = {
        "invalid_login": "The email or password is incorrect.",
        "inactive": "The email or password is incorrect.",
    }


class PasswordResetForm(BootstrapMixin, auth_forms.PasswordResetForm):
    def get_users(self, email):
        """Include users who never set a password, which Django leaves out, so
        that someone whose invitation expired can still get in."""
        return User.objects.filter(email__iexact=email, is_active=True)


class SavePasswordOnlyMixin:
    def save(self, commit=True):
        """Write only the password. Django writes every column, which could undo
        a suspension or role change made since the user was loaded."""
        user = super().save(commit=False)
        if commit:
            user.save(update_fields=["password"])
        return user


class SetPasswordForm(SavePasswordOnlyMixin, BootstrapMixin, auth_forms.SetPasswordForm):
    pass


class PasswordChangeForm(SavePasswordOnlyMixin, BootstrapMixin, auth_forms.PasswordChangeForm):
    pass


class ProfileForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "name"}))


class UserForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=254)
    is_admin = forms.BooleanField(
        label="Administrator",
        required=False,
        help_text="Can manage all users, categories and courses.",
    )
