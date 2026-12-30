"""Use case for adding many users from a pasted list and enrolling them."""

import json
from dataclasses import dataclass
from hashlib import sha256

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from identity.models import User
from identity.policy import require_admin
from identity.rules import ListedPerson, parse_people
from identity.services import create_users

from .models import Course, Enrolment, Role
from .policy import require_change
from .services import check_role_change, enrol

MAX_LINES = 500


@dataclass
class Row:
    """What happens to one person. A new account has no `user` until it is saved."""

    person: ListedPerson
    user: User | None = None
    enrolment: Enrolment | None = None
    mistake: str = ""
    is_new: bool = False
    enrols: bool = False


@dataclass
class Plan:
    course: Course | None
    rows: list[Row]

    @property
    def mistakes(self):
        return [row for row in self.rows if row.mistake]

    @property
    def new_count(self):
        return sum(row.is_new for row in self.rows)

    @property
    def enrol_count(self):
        return sum(row.enrols for row in self.rows)

    @property
    def can_save(self):
        return not self.mistakes and bool(self.new_count or self.enrol_count)

    @property
    def version(self):
        """Changes with everything that the preview shows."""
        rows = [
            (
                row.person.line,
                row.person.name,
                row.person.email,
                row.user and (row.user.pk, row.user.name),
                row.enrolment and row.enrolment.pk,
                row.mistake,
                row.enrols,
            )
            for row in self.rows
        ]
        course = self.course and (self.course.pk, str(self.course))
        return sha256(json.dumps([course, rows]).encode()).hexdigest()


class ListChanged(ValidationError):
    """`plan` is what would happen now."""

    def __init__(self, plan):
        super().__init__(
            "Nothing was saved now, because the list, an account or the course is not the "
            "same as when you checked. Look at the new result below."
        )
        self.plan = plan


def plan_import(actor, text, *, course_id=None):
    """Work out what would happen, without changing anything."""
    require_admin(actor)
    people = parse_people(text)
    if not people:
        raise ValidationError({"people": "The list is empty."})
    if len(people) > MAX_LINES:
        raise ValidationError(
            {"people": f"The list has {len(people)} people. Add at most {MAX_LINES} at a time."}
        )
    course = None
    if course_id is not None:
        course = Course.objects.filter(pk=course_id, is_archived=False).first()
        if course is None:
            raise ValidationError({"course": "This course was archived. Choose another."})
    emails = [person.email for person in people if not person.mistake]
    users = {user.email.lower(): user for user in User.objects.filter(email__in=emails)}
    enrolments = {}
    if course:
        found = course.enrolments.filter(user__in=users.values()).select_related("user")
        enrolments = {enrolment.user_id: enrolment for enrolment in found}
    rows = []
    for person in people:
        user = None if person.mistake else users.get(person.email)
        row = Row(person, user, enrolments.get(user.pk) if user else None, person.mistake)
        row.mistake = row.mistake or _find_mistake(row)
        row.is_new = not row.mistake and user is None
        is_student = row.enrolment is not None and row.enrolment.is_active
        row.enrols = bool(course and not row.mistake and not is_student)
        rows.append(row)
    return Plan(course, rows)


def _find_mistake(row):
    if row.user and not row.user.is_active:
        return "This user is suspended."
    if row.enrolment is None or row.enrolment.role == Role.STUDENT:
        return ""
    if row.enrolment.is_active:
        return "This user is a teacher in the course."
    try:
        check_role_change(row.enrolment, Role.STUDENT)
    except ValidationError as error:
        return error.messages[0]
    return ""


@transaction.atomic
def import_people(actor, text, *, course_id=None, seen_version, site):
    """Do what the preview with `seen_version` showed, or nothing at all."""
    require_admin(actor)
    if course_id is not None and Course.objects.filter(pk=course_id, is_archived=False).exists():
        require_change(actor, course_id)  # locks the course
    plan = plan_import(actor, text, course_id=course_id)
    if plan.version != seen_version or not plan.can_save:
        raise ListChanged(plan)
    new_rows = [row for row in plan.rows if row.is_new]
    try:
        users = create_users(
            actor, [(row.person.name, row.person.email) for row in new_rows], site=site
        )
    except ValidationError:  # someone else just created one of them
        raise ListChanged(plan_import(actor, text, course_id=course_id)) from None
    for row, user in zip(new_rows, users, strict=True):
        row.user = user
    if plan.course:
        _enrol(actor, plan)
    return plan


def _enrol(actor, plan):
    now, first_time = timezone.now(), []
    for row in plan.rows:
        if row.enrols and row.enrolment:
            enrol(actor, plan.course.pk, email=row.user.email, role=Role.STUDENT)
        elif row.enrols:
            first_time.append(row.user)
    Enrolment.objects.bulk_create(
        Enrolment(user=user, course=plan.course, role=Role.STUDENT, joined_at=now)
        for user in first_time
    )
    audit.record_all(
        audit.build(
            actor, Action.ENROLLED, subject=user, course=plan.course, new=Role.STUDENT.label
        )
        for user in first_time
    )
