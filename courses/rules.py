"""Domain rules, testable without a database."""

from dataclasses import dataclass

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
