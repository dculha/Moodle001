"""Domain rules, testable without a database."""

from django.core.exceptions import ValidationError


def check_own_admin_access(*, is_self, is_admin, is_active):
    """Admins cannot lock themselves out, so an active admin always remains."""
    if is_self and not is_active:
        raise ValidationError("You cannot suspend your own account.")
    if is_self and not is_admin:
        raise ValidationError("You cannot remove your own administrator role.")
