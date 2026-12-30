"""Domain rules, testable without a database."""

import re
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError

TEACHER = "teacher"
STUDENT = "student"

# Everything else about a course is changed by admins only.
TEACHER_EDITABLE_FIELDS = {"description", "is_visible"}


@dataclass(frozen=True)
class CourseAccess:
    """What one user may do in one course. `role` is None without an active enrolment."""

    is_admin: bool
    role: str | None
    is_visible: bool
    is_archived: bool

    @property
    def can_manage(self):
        return self.is_admin or self.role == TEACHER

    @property
    def can_view(self):
        return self.can_manage or (self.role == STUDENT and self.is_visible)

    def can_view_item(self, section_is_visible, item_is_visible):
        return self.can_manage or (self.can_view and section_is_visible and item_is_visible)

    @property
    def can_change(self):
        return self.can_manage and not self.is_archived

    def can_edit_fields(self, fields):
        return self.is_admin or (self.can_manage and set(fields) <= TEACHER_EDITABLE_FIELDS)

    def can_manage_role(self, role):
        """Teachers enrol and unenrol students only; admins handle everyone."""
        return self.is_admin or (self.can_manage and role == STUDENT)


def check_not_archived(is_archived):
    if is_archived:
        raise ValidationError("This course is archived, so it cannot be changed.")


def check_link(url):
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValidationError("Enter an address that starts with http:// or https://.")


def get_video_embed_url(url):
    """Turn an ordinary YouTube or Vimeo address into the one for embedding.

    Only the video's ID is taken from the input, so nothing else can be embedded.
    """
    check_link(url)
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    query = parse_qs(parts.query)

    if host in ("youtube.com", "music.youtube.com", "youtube-nocookie.com", "youtu.be"):
        if host == "youtu.be":
            video_id = parts.path.strip("/")
        elif parts.path.rstrip("/") == "/watch":
            video_id = query.get("v", [""])[0]
        else:
            match = re.fullmatch(r"/(?:embed|shorts|live)/([^/]+)/?", parts.path)
            video_id = match[1] if match else ""
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            return f"https://www.youtube-nocookie.com/embed/{video_id}"

    if host in ("vimeo.com", "player.vimeo.com"):
        # Unlisted videos also need the hash that follows the ID.
        match = re.fullmatch(r"/(?:video/)?([0-9]+)(?:/([0-9a-f]+))?/?", parts.path)
        if match:
            video_hash = match[2] or query.get("h", [""])[0]
            suffix = f"?h={video_hash}" if re.fullmatch(r"[0-9a-f]+", video_hash) else ""
            return f"https://player.vimeo.com/video/{match[1]}{suffix}"

    raise ValidationError(
        "Enter the address of a YouTube or Vimeo video. Add videos from other sites as a link."
    )


def is_due_year(year):
    """Rules out mistyped years. The very first and last dates that Python knows
    cannot be converted between time zones, which would break every page."""
    return 2000 <= year < 2100


def move_due_date(due_at, days):
    """Keeps the time of day in the zone of `due_at`, also when the clocks change."""
    try:
        moved = due_at + timedelta(days=days)
    except OverflowError:
        moved = None
    if moved is None or not is_due_year(moved.year):
        raise ValidationError({"days": "This moves a due date outside the years 2000 to 2099."})
    return moved


# Without O, 0, I, 1 and L, which look alike.
JOIN_CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 10


def normalise_join_code(text):
    """Return a typed code as it is stored, or None if it cannot be one."""
    code = "".join(text.split()).replace("-", "").upper()
    if len(code) != JOIN_CODE_LENGTH or not set(code) <= set(JOIN_CODE_LETTERS):
        return None
    return code


def format_join_code(code):
    """In two halves, which are easier to read and type."""
    half = JOIN_CODE_LENGTH // 2
    return f"{code[:half]}-{code[half:]}"
