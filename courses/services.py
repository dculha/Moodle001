"""Use cases: permission checks and transactions live here."""

import secrets

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from identity.editing import check_version
from identity.models import User
from identity.policy import is_admin, require_admin
from identity.services import list_users

from .hooks import has_work
from .models import Category, Course, Enrolment, Role
from .policy import require_change, require_manage
from .rules import JOIN_CODE_LENGTH, JOIN_CODE_LETTERS, normalise_join_code

# Categories


def list_categories(actor):
    require_admin(actor)
    return Category.objects.annotate(course_count=Count("courses")).order_by("name")


def get_category(actor, category_id):
    require_admin(actor)
    return get_object_or_404(Category, pk=category_id)


def create_category(actor, *, name):
    require_admin(actor)
    return _save_category(Category(name=name))


@transaction.atomic
def rename_category(actor, category_id, *, name):
    require_admin(actor)
    category = get_object_or_404(Category.objects.select_for_update(), pk=category_id)
    category.name = name
    return _save_category(category, update_fields=["name"])


def delete_category(actor, category_id):
    category = get_category(actor, category_id)
    try:
        with transaction.atomic():
            category.delete()
    except (ProtectedError, IntegrityError):
        raise ValidationError(
            "This category contains courses. Move them to another category first."
        ) from None
    return category


def _save_category(category, **kwargs):
    try:
        with transaction.atomic():
            category.save(**kwargs)
    except IntegrityError:
        raise ValidationError({"name": "Another category already has this name."}) from None
    return category


# Courses


def list_courses(actor, search=""):
    require_admin(actor)
    courses = Course.objects.select_related("category").order_by("is_archived", "code")
    if search:
        courses = courses.filter(Q(code__icontains=search) | Q(title__icontains=search))
    return courses


def list_own_enrolments(actor):
    """The actor's courses, without those hidden from them as a student."""
    return (
        Enrolment.objects.filter(user=actor, is_active=True)
        .exclude(role=Role.STUDENT, course__is_visible=False)
        .select_related("course__category")
        .order_by("course__is_archived", "course__title", "pk")
    )


@transaction.atomic
def create_course(actor, *, category, code, title, description):
    """Create a course, hidden from students until someone makes it visible."""
    require_admin(actor)
    _lock_category(category)
    course = Course(category=category, code=code, title=title, description=description)
    return _save_course(course)


@transaction.atomic
def update_course(actor, course_id, *, form_version=None, **changes):
    course, access = require_change(actor, course_id)
    if not access.can_edit_fields(changes):
        raise PermissionDenied("Only an administrator can change this.")
    current = {name: getattr(course, name) for name in changes}
    check_version(form_version, current=current, wanted=changes)
    if "category" in changes:
        _lock_category(changes["category"])
    for field, value in changes.items():
        setattr(course, field, value)
    return _save_course(course, update_fields=list(changes))


@transaction.atomic
def set_course_archived(actor, course_id, *, is_archived):
    require_admin(actor)
    course = get_object_or_404(Course.objects.select_for_update(), pk=course_id)
    if is_archived != course.is_archived:
        course.is_archived = is_archived
        course.archived_at = timezone.now() if is_archived else None
        course.save(update_fields=["is_archived", "archived_at"])
    return course


def _lock_category(category):
    """Keep the category from being deleted until the course using it is saved."""
    if not Category.objects.select_for_update().filter(pk=category.pk).exists():
        raise ValidationError({"category": "This category was just deleted. Choose another."})


def _save_course(course, **kwargs):
    try:
        with transaction.atomic():
            course.save(**kwargs)
    except IntegrityError:
        raise ValidationError({"code": "Another course already has this code."}) from None
    return course


# Enrolment


def list_participants(actor, course_id):
    course, _ = require_manage(actor, course_id)
    return (
        course.enrolments.filter(is_active=True)
        .select_related("user")
        .order_by("-role", "user__name", "pk")  # teachers first
    )


def search_users_to_enrol(actor, course_id, search):
    """Active users not yet in the course. Admins only: teachers enter an exact
    email address instead, so they cannot browse everyone."""
    require_admin(actor)
    enrolled = Enrolment.objects.filter(course_id=course_id, is_active=True)
    return (
        list_users(actor, search)
        .filter(is_active=True)
        .exclude(pk__in=enrolled.values("user_id"))
    )


@transaction.atomic
def enrol(actor, course_id, *, email, role):
    """Enrol a user, or reactivate their earlier enrolment with its work."""
    course, access = require_change(actor, course_id)
    if not access.can_manage_role(role):
        raise PermissionDenied("Only an administrator can enrol teachers.")
    user = User.objects.filter(email__iexact=email.strip(), is_active=True).first()
    if user is None:
        raise ValidationError("No active user has this email address.")
    enrolment = Enrolment.objects.filter(user=user, course=course).first()
    if enrolment is None:
        enrolment = Enrolment.objects.create(
            user=user, course=course, role=role, joined_at=timezone.now()
        )
        _record(actor, Action.ENROLLED, enrolment, new=Role(role).label)
        return enrolment
    if enrolment.is_active:
        raise ValidationError(f"{user.name} is already enrolled in this course.")
    if not access.can_manage_role(enrolment.role):
        raise ValidationError(
            f"{user.name} was a teacher in this course. Ask an administrator to enrol them."
        )
    _check_role_change(enrolment, role)
    old_role = enrolment.get_role_display()
    enrolment.role, enrolment.is_active = role, True
    enrolment.save(update_fields=["role", "is_active"])
    _record(actor, Action.ENROLLED_AGAIN, enrolment, old=old_role, new=Role(role).label)
    return enrolment


@transaction.atomic
def unenrol(actor, course_id, enrolment_id):
    """Remove access but keep the enrolment, and with it any submissions and grades."""
    course, access = require_change(actor, course_id)
    enrolment = _get_active_enrolment(course, enrolment_id)
    if not access.can_manage_role(enrolment.role):
        raise PermissionDenied("Only an administrator can unenrol teachers.")
    enrolment.is_active = False
    enrolment.save(update_fields=["is_active"])
    _record(actor, Action.UNENROLLED, enrolment, old=enrolment.get_role_display())
    return enrolment


@transaction.atomic
def change_role(actor, course_id, enrolment_id, *, role):
    require_admin(actor)
    course, _ = require_change(actor, course_id)
    enrolment = _get_active_enrolment(course, enrolment_id)
    _check_role_change(enrolment, role)
    if role != enrolment.role:
        old_role = enrolment.get_role_display()
        enrolment.role = Role(role)
        enrolment.save(update_fields=["role"])
        _record(actor, Action.ROLE_CHANGED, enrolment, old=old_role, new=Role(role).label)
    return enrolment


def _record(actor, action, enrolment, **values):
    audit.record(actor, action, subject=enrolment.user, course=enrolment.course, **values)


def _check_role_change(enrolment, role):
    if role != enrolment.role and has_work(enrolment):
        raise ValidationError(
            f"{enrolment.user.name} has work or grades in this course, so their role "
            "cannot be changed."
        )


def _get_active_enrolment(course, enrolment_id):
    return get_object_or_404(
        course.enrolments.select_related("user"), pk=enrolment_id, is_active=True
    )


# Joining with a code


@transaction.atomic
def turn_on_join_code(actor, course_id, *, replace=False):
    """Give the course a code. A present one is kept unless `replace` is set."""
    course, _ = require_change(actor, course_id)
    if replace or not course.join_code:
        course.join_code = "".join(
            secrets.choice(JOIN_CODE_LETTERS) for _ in range(JOIN_CODE_LENGTH)
        )
        course.save(update_fields=["join_code"])
    return course


@transaction.atomic
def turn_off_join_code(actor, course_id):
    course, _ = require_change(actor, course_id)
    course.join_code = None
    course.save(update_fields=["join_code"])
    return course


@transaction.atomic
def join_course(actor, code):
    """Enrol the actor as a student. Every code that does not work gives the same
    message, so that it reveals nothing about the course. Only people who are or
    were in the course learn more, because they know it already."""
    code = normalise_join_code(code)
    # Locked like every change to a course. After waiting for the lock, the
    # database checks these conditions again.
    course = code and (
        Course.objects.select_for_update()
        .filter(join_code=code, is_visible=True, is_archived=False)
        .first()
    )
    if not course:
        raise ValidationError("This code does not work. Check it, or ask your teacher.")
    enrolment = course.enrolments.filter(user=actor).first()
    if enrolment and enrolment.is_active:
        raise ValidationError("You are already in this course.")
    if enrolment:
        raise ValidationError(
            "You were unenrolled from this course. Ask your teacher to enrol you again."
        )
    enrolment = Enrolment.objects.create(
        user=actor, course=course, role=Role.STUDENT, joined_at=timezone.now()
    )
    _record(
        actor,
        Action.ENROLLED,
        enrolment,
        new=Role.STUDENT.label,
        details="Joined with a code",
    )
    return course


# The log


def search_log(actor, **filters):
    """Every entry. Email addresses can be searched because admins see them all."""
    require_admin(actor)
    return audit.search(by_email=True, **filters)


def get_shown_before(actor, entry):
    """Teachers of a copy may not know the course that it was copied from."""
    if entry.action == Action.COURSE_COPIED and not is_admin(actor):
        return ""
    return entry.old


def search_course_log(actor, course_id, **filters):
    require_manage(actor, course_id)
    return audit.search(course_id=course_id, **filters)


def identify_people(actor, entries, course=None):
    """Something by which to recognise each user in the entries, by user ID. Names
    are not enough: they are not unique, and users change their own. Only admins
    change email addresses.

    Teachers see the addresses of people in their course only. `course` is needed
    unless the actor is an admin."""
    users = {
        user.pk: user for entry in entries for user in (entry.actor, entry.subject) if user
    }
    if is_admin(actor):
        return {pk: user.email for pk, user in users.items()}
    require_manage(actor, course.pk)
    known = set(
        course.enrolments.filter(user__in=users).values_list("user_id", flat=True)
    )

    def identify(user):
        if user.pk in known:
            return user.email
        return "Administrator" if user.is_admin else "Former administrator"

    return {pk: identify(user) for pk, user in users.items()}
