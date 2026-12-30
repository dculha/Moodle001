from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from .rules import NAME_LENGTH


class UserManager(BaseUserManager):
    def create_user(self, email, name, password=None, **extra):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email.strip().lower(), name=name, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, name, password=None, **extra):
        return self.create_user(
            email, name, password, is_admin=True, is_superuser=True, **extra
        )

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=NAME_LENGTH)
    is_admin = models.BooleanField(
        default=False, help_text="LMS administrator, a system-wide role."
    )
    is_active = models.BooleanField(
        default=True, help_text="Turn off to suspend the user instead of deleting."
    )
    session_version = models.PositiveIntegerField(
        default=0, editable=False, help_text="Raised to end every open session."
    )
    date_joined = models.DateTimeField(default=timezone.now, editable=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="user_email_case_insensitive"),
        ]

    def get_session_auth_hash(self):
        """Django ends any session whose stored hash no longer matches this."""
        return f"{super().get_session_auth_hash()}:{self.session_version}"

    def __str__(self):
        return f"{self.name} <{self.email}>"


class SignInFailure(models.Model):
    """A wrong password, once for the email address and once for the network
    address. Deleted after a few minutes."""

    key = models.CharField(max_length=64, help_text="A hash of one of the two.")
    created_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["key"], name="sign_in_failure_key")]


class PasswordResetRequest(models.Model):
    """Waits for the `send_emails` command. The address may belong to nobody."""

    email = models.CharField(max_length=254)
    site = models.CharField(max_length=300, help_text="For the link, with http or https.")
    created_at = models.DateTimeField()
    send_after = models.DateTimeField()


class Invitation(models.Model):
    """Waits for the `send_emails` command. Holds no link."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    site = models.CharField(max_length=300, help_text="For the link, with http or https.")
    created_at = models.DateTimeField()
    send_after = models.DateTimeField()
    first_tried_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Invitation for {self.user}"
