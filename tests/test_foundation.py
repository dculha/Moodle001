import runpy

import pytest
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, connection
from django.urls import reverse

User = get_user_model()


def test_home_page_loads(client):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    assert "Learning Management System" in response.content.decode()


@pytest.mark.parametrize("debug, secure", [("1", False), ("0", True)])
def test_cookies_require_https_outside_development(monkeypatch, debug, secure):
    monkeypatch.setenv("LMS_DEBUG", debug)
    monkeypatch.setenv("LMS_SECRET_KEY", "test")
    loaded = runpy.run_path(str(settings.BASE_DIR / "config" / "settings.py"))
    assert loaded["SESSION_COOKIE_SECURE"] is loaded["CSRF_COOKIE_SECURE"] is secure


@pytest.mark.django_db
def test_database_is_postgresql():
    with connection.cursor() as cursor:
        cursor.execute("select version()")
        assert cursor.fetchone()[0].startswith("PostgreSQL")


@pytest.mark.django_db
def test_password_is_hashed_and_email_login_ignores_case():
    user = User.objects.create_user("Ada@Example.com", "Ada", "a-long-passphrase")
    assert "a-long-passphrase" not in user.password
    assert authenticate(username="ADA@example.com", password="a-long-passphrase") == user


@pytest.mark.django_db
def test_suspended_user_cannot_authenticate():
    User.objects.create_user("ada@example.com", "Ada", "a-long-passphrase", is_active=False)
    assert authenticate(username="ada@example.com", password="a-long-passphrase") is None


@pytest.mark.django_db
def test_email_is_unique_regardless_of_case():
    User.objects.create_user("ada@example.com", "Ada")
    with pytest.raises(IntegrityError):
        User.objects.create(email="ADA@example.com", name="Other")


@pytest.mark.django_db
def test_new_users_are_not_admins():
    assert User.objects.create_user("ada@example.com", "Ada").is_admin is False
