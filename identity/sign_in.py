"""Limits how many passwords can be tried.

Failures are counted in the database, because the site runs as several processes.
The keys are hashed: people sometimes type their password in the email field.
"""

from dataclasses import dataclass
from datetime import timedelta
from ipaddress import ip_address, ip_network

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import SignInFailure

WINDOW = timedelta(minutes=15)
PER_EMAIL = 10
# Higher, because a whole classroom can share one network address.
PER_ADDRESS = 100


@dataclass(frozen=True)
class Attempt:
    by_email: SignInFailure
    by_address: SignInFailure | None


def begin_attempt(email, address):
    """Count an attempt as failed until `succeed` says otherwise, so that many
    simultaneous attempts cannot pass the limit together. `address` can be None."""
    now = timezone.now()
    SignInFailure.objects.filter(created_at__lt=now - WINDOW).delete()

    def record(key):
        return SignInFailure.objects.create(key=key, created_at=now)

    attempt = Attempt(
        record(_email_key(email)), record(_hash("address", address)) if address else None
    )
    message = None
    if _count_others(attempt.by_email) >= PER_EMAIL:
        # The same whether or not the account exists.
        message = "Too many attempts. Try again in 15 minutes, or reset your password."
    elif attempt.by_address and _count_others(attempt.by_address) >= PER_ADDRESS:
        message = "Too many attempts from your network. Try again in 15 minutes."
    if message:
        # Refused attempts do not count, or waiting would not help.
        attempt.by_email.delete()
        if attempt.by_address:
            attempt.by_address.delete()
        raise ValidationError(message)
    return attempt


def succeed(attempt):
    """Forget the failures for this email address. Those for the network address
    stay, or an attacker could reset them with an account of their own."""
    SignInFailure.objects.filter(key=attempt.by_email.key).delete()
    if attempt.by_address:
        attempt.by_address.delete()


def forget_failures(email):
    SignInFailure.objects.filter(key=_email_key(email)).delete()


def get_client_address(meta):
    """The visitor's network address, or None if it cannot be known. With proxies
    in front, only what they add to X-Forwarded-For can be trusted."""
    text = meta.get("REMOTE_ADDR", "")
    if settings.PROXY_COUNT:
        forwarded = meta.get("HTTP_X_FORWARDED_FOR", "").split(",")
        if len(forwarded) < settings.PROXY_COUNT:
            return None
        text = forwarded[-settings.PROXY_COUNT].strip()
    try:
        address = ip_address(text)
    except ValueError:
        return None
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return None  # a proxy that the settings do not mention: everyone looks the same
    if address.version == 6:
        # One customer usually has a whole /64 network.
        return str(ip_network((address, 64), strict=False))
    return str(address)


def _count_others(failure):
    return SignInFailure.objects.filter(key=failure.key).exclude(pk=failure.pk).count()


def _email_key(email):
    # In capitals, as the database compares, which can make "ı" equal "i".
    return _hash("email", email.strip().upper())


def _hash(kind, text):
    return salted_hmac(f"identity.sign_in.{kind}", text, algorithm="sha256").hexdigest()
