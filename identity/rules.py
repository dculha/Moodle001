"""Domain rules, testable without a database."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

NAME_LENGTH = 150
EMAIL_LENGTH = 254


def check_own_admin_access(*, is_self, is_admin, is_active):
    """Admins cannot lock themselves out, so an active admin always remains."""
    if is_self and not is_active:
        raise ValidationError("You cannot suspend your own account.")
    if is_self and not is_admin:
        raise ValidationError("You cannot remove your own administrator role.")


@dataclass
class ListedPerson:
    """One line of a pasted list. `mistake` is empty if the line can be used."""

    line: int
    name: str
    email: str
    mistake: str = ""


def parse_people(text):
    """Read a name and an email address from each line. Columns copied from a
    spreadsheet are separated by tabs. Without a tab, the last word is the address."""
    people, first_lines = [], {}
    # Not splitlines(), which also splits at rare characters inside a name.
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if not line.strip():
            continue
        cells = [" ".join(cell.split()) for cell in line.rstrip().split("\t")]
        if len(cells) == 1:
            name, _, email = cells[0].rpartition(" ")
            cells = [name.rstrip(",; "), email]
        person = ListedPerson(number, cells[0], cells[1].lower())
        person.mistake = _find_mistake(person, len(cells))
        if not person.mistake:
            first = first_lines.setdefault(person.email, number)
            if first != number:
                person.mistake = f"This address is also on line {first}."
        people.append(person)
    return people


def _find_mistake(person, cell_count):
    if cell_count > 2:
        return "There are more than two columns."
    try:
        validate_email(person.email)
    except ValidationError:
        return "This is not a valid email address."
    if len(person.email) > EMAIL_LENGTH:
        return "The email address is too long."
    if not person.name:
        return "The name is missing."
    if len(person.name) > NAME_LENGTH:
        return f"The name is longer than {NAME_LENGTH} characters."
    return ""
