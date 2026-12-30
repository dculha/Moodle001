from django import forms
from django.contrib.auth import forms as auth_forms

from .editing import EditConflict, describe, differing, get_version
from .password_reset import request_password_reset
from .rules import check_email_letters
from .sign_in import begin_attempt, forget_failures, get_client_address, succeed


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


class EditMixin:
    """For forms that edit what others may edit at the same time. Pages must show
    it with includes/form_fields.html, which also sends the version back."""

    form_version = None
    present_values = ()

    def track(self, values):
        """Remember what is being edited. After a mistake this stays what the user
        first saw. A page that sends no version is treated as out of date."""
        self.form_version = (
            self.data.get("form_version", "") if self.is_bound else get_version(values)
        )

    def add_error(self, field, error):
        super().add_error(field, error)
        if isinstance(error, EditConflict):
            # Saving again now replaces the values that are shown.
            self.form_version = get_version(error.current)
            self.present_values = [
                (self[name].label, describe(error.current[name]))
                for name in differing(error.current, self.cleaned_data)
                if name in self.fields
            ]


class SignInForm(BootstrapMixin, auth_forms.AuthenticationForm):
    username = auth_forms.UsernameField(
        label="Email", widget=forms.EmailInput(attrs={"autofocus": True})
    )
    # Also shown for suspended users, so it never reveals that an account exists.
    error_messages = {
        "invalid_login": "The email or password is incorrect.",
        "inactive": "The email or password is incorrect.",
    }

    def clean(self):
        email, password = (self.cleaned_data.get(name) for name in ("username", "password"))
        if not (email and password):
            return super().clean()
        address = get_client_address(self.request.META) if self.request else None
        attempt = begin_attempt(email, address)
        data = super().clean()  # refuses a wrong password
        succeed(attempt)
        return data


class PasswordResetForm(BootstrapMixin, auth_forms.PasswordResetForm):
    def save(self, *, request, **options):
        site = request.build_absolute_uri("/").rstrip("/")
        request_password_reset(self.cleaned_data["email"], site)


class SavePasswordOnlyMixin:
    def save(self, commit=True):
        """Write only the password. Django writes every column, which could undo
        a suspension or role change made since the user was loaded."""
        user = super().save(commit=False)
        if commit:
            user.save(update_fields=["password"])
        return user


class SetPasswordForm(SavePasswordOnlyMixin, BootstrapMixin, auth_forms.SetPasswordForm):
    def save(self, commit=True):
        """Whoever got the email may sign in at once, also after too many attempts."""
        user = super().save(commit)
        if commit:
            forget_failures(user.email)
        return user


class PasswordChangeForm(SavePasswordOnlyMixin, BootstrapMixin, auth_forms.PasswordChangeForm):
    pass


class ProfileForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "name"}))


class UserForm(EditMixin, BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=254, validators=[check_email_letters])
    is_admin = forms.BooleanField(
        label="Administrator",
        required=False,
        help_text="Can manage all users, categories and courses.",
    )
