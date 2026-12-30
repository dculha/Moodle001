import pytest
from helpers import make_user

from courses.models import Category, Course, Enrolment
from courses.rules import STUDENT, TEACHER


@pytest.fixture(autouse=True)
def upload_folder(settings, tmp_path):
    """Keep test uploads out of the real folder."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture(params=["chromium", "firefox", "webkit"])
def browser_name(request):
    """Repeats a test in each browser. WebKit is the engine of Safari."""
    return request.param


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
