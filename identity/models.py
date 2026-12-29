from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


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
    name = models.CharField(max_length=150)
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
