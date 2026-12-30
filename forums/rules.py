"""Domain rules, testable without a database."""

from django.core.exceptions import ValidationError


def check_accepts_replies(is_locked):
    if is_locked:
        raise ValidationError("This discussion is locked, so it accepts no replies.")


def can_edit_post(*, is_author, is_deleted):
    """Not even teachers change someone else's words."""
    return is_author and not is_deleted


def can_delete_reply(*, is_author, can_manage, is_deleted):
    return (is_author or can_manage) and not is_deleted


def can_delete_discussion(*, is_author, can_manage, has_replies):
    """Authors cannot take other people's replies away with it."""
    return can_manage or (is_author and not has_replies)
