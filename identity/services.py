"""Use cases: permission checks and transactions live here."""

import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404

from audit import services as audit
from audit.models import Action

from .editing import check_version
from .invitations import queue_invitations, send_invitation
from .models import User
from .policy import require_admin
from .rules import check_own_admin_access

logger = logging.getLogger(__name__)


def update_profile(actor, *, name):
    actor.name = name
    actor.save(update_fields=["name"])


def list_users(actor, search=""):
    require_admin(actor)
    users = User.objects.order_by("name", "pk")
    if search:
        users = users.filter(Q(name__icontains=search) | Q(email__icontains=search))
    return users


def get_user(actor, user_id):
    require_admin(actor)
    return get_object_or_404(User, pk=user_id)


def create_user(actor, *, name, email, is_admin, build_absolute_uri):
    """Create a user without a password and email them a link to choose one.

    Returns the user and whether the email was sent. The account is kept if
    sending fails, because the user can still ask for a password reset.
    """
    require_admin(actor)
    try:
        with transaction.atomic():
            user = User.objects.create_user(email, name, is_admin=is_admin)
            if is_admin:
                audit.record(actor, Action.ADMIN_GIVEN, subject=user, details="New account")
    except IntegrityError:
        raise _email_taken() from None
    return user, _send_invitation(user, build_absolute_uri)


@transaction.atomic
def create_users(actor, people, *, site):
    """Create users without a password from names and valid email addresses, and
    queue their invitations. `site` is the start of the link."""
    require_admin(actor)
    users = []
    for name, email in people:
        user = User(name=name, email=email.lower())
        user.set_unusable_password()
        users.append(user)
    try:
        with transaction.atomic():
            User.objects.bulk_create(users)
    except IntegrityError:
        raise _email_taken() from None
    queue_invitations(users, site)
    return users


def get_user_values(user):
    """What the form for editing a user shows."""
    return {"name": user.name, "email": user.email, "is_admin": user.is_admin}


def update_user(
    actor, user_id, *, name, email, is_admin, build_absolute_uri, form_version=None
):
    """Edit a user, and invite them again if their email changed before they
    chose a password, because the change makes the earlier link invalid.

    Returns the user and whether the invitation was sent, or None if none was due.
    """
    email = email.strip().lower()
    try:
        with transaction.atomic():
            user = _lock_for_change(actor, user_id)
            check_version(
                form_version,
                current=get_user_values(user),
                wanted={"name": name, "email": email, "is_admin": is_admin},
            )
            check_own_admin_access(
                is_self=user.pk == actor.pk, is_admin=is_admin, is_active=user.is_active
            )
            invite = email != user.email and user.is_active and not user.has_usable_password()
            role_changed = is_admin != user.is_admin
            user.name, user.email, user.is_admin = name, email, is_admin
            user.save(update_fields=["name", "email", "is_admin"])
            if role_changed:
                action = Action.ADMIN_GIVEN if is_admin else Action.ADMIN_REMOVED
                audit.record(actor, action, subject=user)
    except IntegrityError:
        raise _email_taken() from None
    return user, _send_invitation(user, build_absolute_uri) if invite else None


@transaction.atomic
def set_user_active(actor, user_id, *, is_active):
    """Suspend or reactivate. Suspension also ends the user's open sessions for
    good, so reactivation does not bring them back."""
    user = _lock_for_change(actor, user_id)
    check_own_admin_access(
        is_self=user.pk == actor.pk, is_admin=user.is_admin, is_active=is_active
    )
    if is_active != user.is_active:
        action = Action.REACTIVATED if is_active else Action.SUSPENDED
        audit.record(actor, action, subject=user)
    user.is_active = is_active
    if not is_active:
        user.session_version += 1
    user.save(update_fields=["is_active", "session_version"])
    return user


def _lock_for_change(actor, user_id):
    """Lock all admins, then the target.

    Without this, two admins demoting each other at the same moment could leave
    the system with no admin.
    """
    require_admin(actor)
    admins = User.objects.select_for_update().filter(is_admin=True).order_by("pk")
    if actor.pk not in {admin.pk for admin in admins if admin.is_active}:
        raise PermissionDenied("Only an administrator can do this.")
    return get_object_or_404(User.objects.select_for_update(), pk=user_id)


def _email_taken():
    return ValidationError({"email": "Another user already has this email address."})


def _send_invitation(user, build_absolute_uri):
    try:
        send_invitation(user, build_absolute_uri)
    except OSError:  # includes every smtplib error
        logger.exception("Could not send the invitation to user %s", user.pk)
        return False
    return True
