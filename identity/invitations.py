"""Emails that invite new users to choose a password.

The page for adding one user sends its email itself. Those for many users are queued
for the `send_emails` command, which also makes the link, so no link is ever stored.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import Invitation
from .password_reset import make_link

logger = logging.getLogger(__name__)

RETRY_AFTER = timedelta(minutes=5)
GIVE_UP_AFTER = timedelta(days=1)  # since the first attempt, so that each is tried


def send_invitation(user, build_absolute_uri):
    context = {
        "user": user,
        "link": build_absolute_uri(make_link(user, "")),
        "reset_link": build_absolute_uri(reverse("password_reset")),
    }
    body = render_to_string("identity/email/invitation.txt", context)
    send_mail("Your LMS account", body, None, [user.email])


def queue_invitations(users, site):
    """Call this in the transaction that creates the users. `site` is the start of the
    link, such as https://example.com."""
    now = timezone.now()
    Invitation.objects.bulk_create(
        Invitation(user=user, site=site, created_at=now, send_after=now) for user in users
    )
    if settings.SEND_NOTIFICATIONS_AT_ONCE:
        transaction.on_commit(send_queued)


def send_queued():
    while handle_next():
        pass


def handle_next():
    """Handle one invitation that is due, and say whether there was one."""
    invitation = _claim_next()
    if invitation is None:
        return False
    user = invitation.user
    try:
        if invitation.first_tried_at < timezone.now() - GIVE_UP_AFTER:
            logger.error("Gave up on the invitation of user %s", user.pk)
        elif user.is_active and not user.has_usable_password():
            send_invitation(user, lambda path: invitation.site + path)
    except Exception:  # one bad email must not hold up the others
        logger.exception("Could not send the invitation to user %s, trying later", user.pk)
    else:
        Invitation.objects.filter(pk=invitation.pk).delete()
    return True


@transaction.atomic
def _claim_next():
    """Postpone the next one before trying it. So no other process takes it, and
    nothing is locked during the sending. Those not tried yet go first."""
    now = timezone.now()
    invitation = (
        Invitation.objects.select_for_update(skip_locked=True, of=("self",))
        .select_related("user")
        .filter(send_after__lte=now)
        .order_by("send_after", "pk")
        .first()
    )
    if invitation:
        invitation.send_after = now + RETRY_AFTER
        invitation.first_tried_at = invitation.first_tried_at or now
        invitation.save(update_fields=["send_after", "first_tried_at"])
    return invitation
