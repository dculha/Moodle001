"""Two admins acting on the same category at the same moment, on real connections."""

import threading
import time

import pytest
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.http import Http404

from courses import services
from courses.models import Category, Course
from identity.models import User

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin():
    return User.objects.create_user("admin@example.com", "Admin", is_admin=True)


@pytest.fixture
def arts():
    return Category.objects.create(name="Arts")


def wait_until_blocked(thread):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and thread.is_alive():
        with connection.cursor() as cursor:
            # Otherwise PostgreSQL repeats its first answer within a transaction.
            cursor.execute("select pg_stat_clear_snapshot()")
            cursor.execute(
                "select 1 from pg_stat_activity"
                " where datname = current_database() and wait_event_type = 'Lock'"
            )
            if cursor.fetchone():
                return
        time.sleep(0.01)
    pytest.fail("The action did not wait for the deletion.")


def error_while_deleting(category, action):
    """Run the action while a deletion of the category is waiting to be committed."""
    errors = []

    def run():
        try:
            action()
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    thread = threading.Thread(target=run, daemon=True)
    with transaction.atomic():
        Category.objects.filter(pk=category.pk).delete()
        thread.start()
        wait_until_blocked(thread)
    thread.join(timeout=10)
    assert not thread.is_alive()
    return errors[0] if errors else None


def test_renaming_does_not_bring_back_a_deleted_category(admin, arts):
    error = error_while_deleting(
        arts, lambda: services.rename_category(admin, arts.pk, name="Fine arts")
    )
    assert isinstance(error, Http404)
    assert not Category.objects.exists()


def test_creating_a_course_in_a_deleted_category(admin, arts):
    error = error_while_deleting(
        arts,
        lambda: services.create_course(
            admin, category=arts, code="AR1", title="Drawing", description=""
        ),
    )
    assert isinstance(error, ValidationError) and "category" in error.message_dict
    assert not Course.objects.exists()


def test_moving_a_course_to_a_deleted_category(admin, arts):
    science = Category.objects.create(name="Science")
    course = Course.objects.create(category=science, code="CS101", title="Programming")
    error = error_while_deleting(
        arts, lambda: services.update_course(admin, course.pk, category=arts)
    )
    assert isinstance(error, ValidationError) and "category" in error.message_dict
    course.refresh_from_db()
    assert course.category == science
