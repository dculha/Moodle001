"""Keeps people who edit the same thing from overwriting each other unnoticed.

A form remembers a version of the values that it showed. The service compares it
with the present values after locking them, and refuses if they changed.
"""

from datetime import datetime
from hashlib import sha256

from django.core.exceptions import ValidationError
from django.db.models import Model
from django.utils import timezone
from django.utils.formats import date_format


class EditConflict(ValidationError):
    """`current` holds the present values by field name."""

    def __init__(self, current):
        super().__init__(
            "Nothing was saved, because this was changed after you opened the page. What "
            "you entered is still here. Compare it with the present values, then save "
            "again to replace them."
        )
        self.current = current


def get_version(values):
    plain = sorted((name, _simplify(value)) for name, value in values.items())
    return sha256(repr(plain).encode()).hexdigest()


def check_version(seen, *, current, wanted):
    """`seen` is None for changes that do not come from a form. Values that are
    already there are no conflict, so a double click is not refused."""
    if seen is None or seen == get_version(current):
        return
    if differing(current, wanted):
        raise EditConflict(current)


def differing(current, wanted):
    """The names of the present values that differ from those wanted."""
    return [
        name for name, value in current.items() if _simplify(value) != _simplify(wanted.get(name))
    ]


def describe(value):
    if value is None or value == "":
        return "Empty"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        return date_format(timezone.localtime(value), "j F Y, H:i")
    return str(value)


def _simplify(value):
    return value.pk if isinstance(value, Model) else value
