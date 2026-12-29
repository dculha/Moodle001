"""UC-3 and UC-4 acceptance criteria, including denied access."""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.http import Http404
from django.urls import reverse

from courses import services
from courses.models import Category, Course, Enrolment
from courses.rules import STUDENT, TEACHER, CourseAccess

User = get_user_model()


def make_user(name, **extra):
    return User.objects.create_user(f"{name.lower()}@example.com", name, **extra)


def enrolment_of(user, course):
    return Enrolment.objects.get(user=user, course=course)


@pytest.fixture
def category(db):
    return Category.objects.create(name="Science")


@pytest.fixture
def course(category):
    return Course.objects.create(
        category=category, code="CS101", title="Programming", is_visible=True
    )


@pytest.fixture
def admin(db):
    return make_user("Admin", is_admin=True)


@pytest.fixture
def teacher(course):
    user = make_user("Tess")
    Enrolment.objects.create(user=user, course=course, role=TEACHER)
    return user


@pytest.fixture
def student(course):
    user = make_user("Sam")
    Enrolment.objects.create(user=user, course=course, role=STUDENT)
    return user


@pytest.fixture
def outsider(db):
    return make_user("Olga")


@pytest.fixture
def as_user(client):
    def sign_in(user):
        client.force_login(user)
        return client

    return sign_in


def url(name, *args):
    return reverse(name, args=args)


# Access rules, without a database


@pytest.mark.parametrize(
    "is_admin, role, is_visible, is_archived, view, manage, change",
    [
        (True, None, False, False, True, True, True),
        (True, None, False, True, True, True, False),
        (False, TEACHER, False, False, True, True, True),
        (False, TEACHER, True, True, True, True, False),
        (False, STUDENT, True, False, True, False, False),
        (False, STUDENT, False, False, False, False, False),
        (False, STUDENT, True, True, True, False, False),
        (False, None, True, False, False, False, False),
    ],
)
def test_access_rule(is_admin, role, is_visible, is_archived, view, manage, change):
    access = CourseAccess(is_admin, role, is_visible, is_archived)
    assert (access.can_view, access.can_manage, access.can_change) == (view, manage, change)


# Categories


def test_admin_manages_categories(as_user, admin):
    client = as_user(admin)
    client.post(url("category_list"), {"name": "Arts"})
    arts = Category.objects.get(name="Arts")
    client.post(url("category_edit", arts.pk), {"name": "Fine arts"})
    assert "Fine arts" in client.get(url("category_list")).content.decode()
    client.post(url("category_delete", arts.pk))
    assert not Category.objects.exists()


def test_category_names_are_unique(as_user, admin, category):
    other = Category.objects.create(name="Arts")
    for page in (url("category_list"), url("category_edit", other.pk)):
        response = as_user(admin).post(page, {"name": "SCIENCE"})
        assert "name" in response.context["form"].errors
    assert Category.objects.count() == 2


def test_category_with_courses_cannot_be_deleted(as_user, admin, course):
    response = as_user(admin).post(url("category_delete", course.category_id), follow=True)
    assert "contains courses" in response.content.decode()
    assert Category.objects.exists()


# UC-3: courses


def test_admin_creates_a_course_hidden_from_students(as_user, admin, category):
    data = {"category": category.pk, "code": "MA1", "title": "Algebra", "is_visible": "on"}
    response = as_user(admin).post(url("course_create"), data)
    course = Course.objects.get(code="MA1")
    assert response.url == url("course_detail", course.pk)
    assert not course.is_visible and not course.is_archived


def test_course_code_is_unique(as_user, admin, course):
    other = Course.objects.create(category=course.category, code="MA1", title="Algebra")
    data = {"category": course.category_id, "code": "cs101", "title": "Copy"}
    for page in (url("course_create"), url("course_edit", other.pk)):
        response = as_user(admin).post(page, data)
        assert "code" in response.context["form"].errors
    assert Course.objects.count() == 2


def test_creating_a_course_without_categories_explains_what_to_do(as_user, admin):
    page = as_user(admin).get(url("course_create")).content.decode()
    assert "Add a category" in page


def test_admin_edits_every_field(as_user, admin, course):
    arts = Category.objects.create(name="Arts")
    data = {"category": arts.pk, "code": "AR1", "title": "Drawing", "description": "Pencils"}
    as_user(admin).post(url("course_edit", course.pk), data)
    course.refresh_from_db()
    assert (course.category, course.code, course.title) == (arts, "AR1", "Drawing")
    assert (course.description, course.is_visible) == ("Pencils", False)


def test_teacher_edits_only_description_and_visibility(as_user, teacher, course):
    data = {"description": "New", "title": "Hacked", "code": "X", "is_archived": "on"}
    as_user(teacher).post(url("course_edit", course.pk), data)
    course.refresh_from_db()
    assert (course.description, course.is_visible) == ("New", False)
    assert (course.title, course.code, course.is_archived) == ("Programming", "CS101", False)
    with pytest.raises(PermissionDenied):
        services.update_course(teacher, course.pk, title="Hacked")


def test_course_list_search(as_user, admin, course):
    def titles(query):
        page = as_user(admin).get(url("course_list"), {"q": query}).context["page"]
        return [found.title for found in page]

    assert titles("") == titles("cs1") == titles("PROGR") == ["Programming"]
    assert titles("nothing") == []


def test_description_is_escaped(as_user, student, course):
    Course.objects.update(description="<script>alert(1)</script>")
    page = as_user(student).get(url("course_detail", course.pk)).content.decode()
    assert "<script>" not in page and "&lt;script&gt;" in page


# Who can open a course


def test_hidden_course_is_open_to_admin_and_teacher_only(
    as_user, admin, teacher, student, outsider, course
):
    def statuses():
        page = url("course_detail", course.pk)
        return [
            as_user(user).get(page).status_code for user in (admin, teacher, student, outsider)
        ]

    assert statuses() == [200, 200, 200, 404]
    Course.objects.update(is_visible=False)
    assert statuses() == [200, 200, 404, 404]


def test_dashboard_lists_only_own_open_courses(as_user, teacher, student, outsider, course):
    def has_course(user):
        return "Programming" in as_user(user).get(url("dashboard")).content.decode()

    assert [has_course(user) for user in (teacher, student, outsider)] == [True, True, False]
    Course.objects.update(is_visible=False)
    assert [has_course(user) for user in (teacher, student)] == [True, False]


def test_only_managers_see_participants(as_user, admin, teacher, student, course):
    def shows_teacher_email(user):
        page = as_user(user).get(url("course_detail", course.pk)).content.decode()
        return "tess@example.com" in page

    assert shows_teacher_email(admin) and shows_teacher_email(teacher)
    assert not shows_teacher_email(student)
    with pytest.raises(PermissionDenied):
        services.list_participants(student, course.pk)


# Archiving


def test_archived_course_is_read_only(as_user, admin, teacher, student, outsider, course):
    as_user(admin).post(url("course_archive", course.pk))
    for user in (admin, teacher, student):
        assert as_user(user).get(url("course_detail", course.pk)).status_code == 200
    enrolment = enrolment_of(student, course)
    for user in (admin, teacher):
        for action in (
            lambda: services.update_course(user, course.pk, description="New"),
            lambda: services.enrol(user, course.pk, email=outsider.email, role=STUDENT),
            lambda: services.unenrol(user, course.pk, enrolment.pk),
        ):
            with pytest.raises(ValidationError, match="archived"):
                action()
        for page in ("course_edit", "enrol"):
            assert "archived" in as_user(user).get(url(page, course.pk)).content.decode()
    with pytest.raises(ValidationError, match="archived"):
        services.change_role(admin, course.pk, enrolment.pk, role=TEACHER)

    as_user(admin).post(url("course_unarchive", course.pk))
    services.update_course(teacher, course.pk, description="New")


# UC-4: enrolment


def test_admin_finds_and_enrols_users(as_user, admin, student, outsider, course):
    make_user("Olgun", is_active=False)
    client = as_user(admin)
    page = url("enrol", course.pk)
    assert client.get(page, {"q": "olg"}).context["results"] == [outsider]
    assert client.get(page, {"q": "sam"}).context["results"] == []  # already enrolled
    response = client.post(f"{page}?q=olg", {"email": outsider.email, "role": TEACHER})
    assert response.url == f"{page}?q=olg"
    assert enrolment_of(outsider, course).role == TEACHER


def test_teacher_enrols_students_by_exact_email(as_user, teacher, outsider, course):
    client = as_user(teacher)
    page = url("enrol", course.pk)
    assert "results" not in client.get(page, {"q": "olga"}).context
    client.post(page, {"email": "olga"})
    assert not outsider.enrolments.exists()
    client.post(page, {"email": "OLGA@example.com", "role": TEACHER})
    assert enrolment_of(outsider, course).role == STUDENT
    with pytest.raises(PermissionDenied):
        services.search_users_to_enrol(teacher, course.pk, "o")


@pytest.mark.parametrize("email", ["nobody@example.com", "gone@example.com"])
def test_unknown_and_suspended_users_cannot_be_enrolled(as_user, teacher, course, email):
    make_user("Gone", is_active=False)
    response = as_user(teacher).post(url("enrol", course.pk), {"email": email})
    assert "No active user" in response.content.decode()


def test_no_duplicate_enrolments(as_user, admin, teacher, student, course):
    for user in (admin, teacher):
        response = as_user(user).post(
            url("enrol", course.pk), {"email": student.email, "role": STUDENT}
        )
        assert "already enrolled" in response.content.decode()
    with pytest.raises(IntegrityError):
        Enrolment.objects.create(user=student, course=course, role=TEACHER)


def test_unenrolling_removes_access_and_enrolling_again_restores_it(
    as_user, teacher, student, course
):
    enrolment = enrolment_of(student, course)
    as_user(teacher).post(url("unenrol", course.pk, enrolment.pk))
    assert as_user(student).get(url("course_detail", course.pk)).status_code == 404
    as_user(teacher).post(url("enrol", course.pk), {"email": student.email})
    assert as_user(student).get(url("course_detail", course.pk)).status_code == 200
    assert enrolment_of(student, course).pk == enrolment.pk


def test_only_admins_manage_teachers(admin, teacher, outsider, course):
    second = services.enrol(admin, course.pk, email=outsider.email, role=TEACHER)
    with pytest.raises(PermissionDenied):
        services.unenrol(teacher, course.pk, second.pk)
    services.unenrol(admin, course.pk, second.pk)
    with pytest.raises(PermissionDenied):
        services.enrol(teacher, course.pk, email=outsider.email, role=TEACHER)
    with pytest.raises(ValidationError, match="Ask an administrator"):
        services.enrol(teacher, course.pk, email=outsider.email, role=STUDENT)


def test_admin_changes_roles(as_user, admin, student, course):
    enrolment = enrolment_of(student, course)
    for name, role in (("make_teacher", TEACHER), ("make_student", STUDENT)):
        as_user(admin).post(url(name, course.pk, enrolment.pk))
        enrolment.refresh_from_db()
        assert enrolment.role == role


def test_a_teacher_has_no_power_in_other_courses(teacher, category, outsider):
    other = Course.objects.create(category=category, code="MA1", title="Algebra", is_visible=True)
    enrolment = Enrolment.objects.create(user=outsider, course=other, role=STUDENT)
    own_course = teacher.enrolments.get().course
    for action in (
        lambda: services.update_course(teacher, other.pk, description="Hacked"),
        lambda: services.enrol(teacher, other.pk, email=teacher.email, role=STUDENT),
        lambda: services.unenrol(teacher, other.pk, enrolment.pk),
        lambda: services.unenrol(teacher, own_course.pk, enrolment.pk),  # mismatched link
    ):
        with pytest.raises(Http404):
            action()
    enrolment.refresh_from_db()
    assert enrolment.is_active


# Denied access

ADMIN_ONLY = {403: ("teacher", "student", "outsider")}
MANAGERS_ONLY = {403: ("student",), 404: ("outsider",)}
PAGES = [
    ("get", "category_list", None, ADMIN_ONLY),
    ("post", "category_list", None, ADMIN_ONLY),
    ("get", "category_edit", "category", ADMIN_ONLY),
    ("post", "category_edit", "category", ADMIN_ONLY),
    ("post", "category_delete", "category", ADMIN_ONLY),
    ("get", "course_list", None, ADMIN_ONLY),
    ("get", "course_create", None, ADMIN_ONLY),
    ("post", "course_create", None, ADMIN_ONLY),
    ("post", "course_archive", "course", ADMIN_ONLY),
    ("post", "course_unarchive", "course", ADMIN_ONLY),
    ("post", "make_teacher", "enrolment", ADMIN_ONLY),
    ("post", "make_student", "enrolment", ADMIN_ONLY),
    ("get", "course_edit", "course", MANAGERS_ONLY),
    ("post", "course_edit", "course", MANAGERS_ONLY),
    ("get", "enrol", "course", MANAGERS_ONLY),
    ("post", "enrol", "course", MANAGERS_ONLY),
    ("post", "unenrol", "enrolment", MANAGERS_ONLY),
]


def state():
    return [list(model.objects.order_by("pk").values()) for model in (Category, Course, Enrolment)]


@pytest.mark.parametrize("method, name, target, denied", PAGES)
def test_denied_access(client, teacher, student, outsider, course, method, name, target, denied):
    args = {
        None: [],
        "category": [course.category_id],
        "course": [course.pk],
        "enrolment": [course.pk, enrolment_of(student, course).pk],
    }[target]
    data = {
        "name": "Hacked",
        "category": course.category_id,
        "code": "HACK",
        "title": "Hacked",
        "email": outsider.email,
        "role": TEACHER,
    }
    users = {"teacher": teacher, "student": student, "outsider": outsider}
    before = state()

    response = getattr(client, method)(url(name, *args), data)
    assert response.status_code == 302 and response.url.startswith(reverse("login"))
    for status, names in denied.items():
        for user_name in names:
            client.force_login(users[user_name])
            assert getattr(client, method)(url(name, *args), data).status_code == status
    assert state() == before


@pytest.mark.parametrize(
    "name", ["course_archive", "course_unarchive", "unenrol", "make_teacher", "make_student"]
)
def test_opening_an_action_link_changes_nothing(as_user, admin, student, course, name):
    args = [course.pk]
    if name in ("unenrol", "make_teacher", "make_student"):
        args.append(enrolment_of(student, course).pk)
    before = state()
    assert as_user(admin).get(url(name, *args)).url == url("course_detail", course.pk)
    assert state() == before


def test_anonymous_and_suspended_users_have_no_access(teacher, course):
    teacher.is_active = False
    for actor in (AnonymousUser(), teacher):
        with pytest.raises(Http404):
            services.list_participants(actor, course.pk)
        with pytest.raises(PermissionDenied):
            services.list_courses(actor)
