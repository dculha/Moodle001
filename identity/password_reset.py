"""Password reset emails, sent by the `send_emails` command.

Every request is queued, also for addresses without an account, so that the time
the page takes says nothing about who has one. The link is made when the email is
sent, so no working link is ever stored.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import PasswordResetRequest, User

logger = logging.getLogger(__name__)

RETRY_AFTER = timedelta(minutes=5)
GIVE_UP_AFTER = timedelta(days=1)


def request_password_reset(email, site):
    """`site` is the start of the link, such as https://example.com."""
    if settings.QUEUE_EMAILS:
        now = timezone.now()
        PasswordResetRequest.objects.create(
            email=email, site=site, created_at=now, send_after=now
        )
        return
    try:
        _send(email, site)
    except OSError:  # includes every smtplib error
        logger.exception("Could not send a password reset email")


def send_queued():
    """Handle every request that is due."""
    while handle_next():
        pass


@transaction.atomic
def handle_next():
    """Handle one request that is due, and say whether there was one."""
    now = timezone.now()
    request = (
        PasswordResetRequest.objects.select_for_update(skip_locked=True)
        .filter(send_after__lte=now)
        .order_by("pk")
        .first()
    )
    if request is None:
        return False
    if request.created_at < now - GIVE_UP_AFTER:
        logger.error("Gave up on password reset request %s", request.pk)
        request.delete()
        return True
    try:
        _send(request.email, request.site)
    except Exception:  # one bad email must not hold up the others
        logger.exception("Could not send password reset request %s, trying later", request.pk)
        request.send_after = now + RETRY_AFTER
        request.save(update_fields=["send_after"])
    else:
        request.delete()
    return True


def make_link(user, site):
    """A link to choose a password. It works once and expires."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return site + reverse("password_reset_confirm", args=[uid, token])


def _send(email, site):
    """Users who never set a password are included, so that someone whose
    invitation expired can still get in."""
    for user in User.objects.filter(email__iexact=email, is_active=True):
        context = {"user": user, "link": make_link(user, site)}
        body = render_to_string("identity/email/password_reset.txt", context)
        send_mail("Reset your LMS password", body, None, [user.email])
