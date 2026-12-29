"""Shared permission checks, called by the application layer of every module."""

from django.core.exceptions import PermissionDenied


def is_admin(actor):
    return actor.is_authenticated and actor.is_active and actor.is_admin


def require_admin(actor):
    if not is_admin(actor):
        raise PermissionDenied("Only an administrator can do this.")
