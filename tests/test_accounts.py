"""UC-1 and UC-2 acceptance criteria, including denied access."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from helpers import edit

from identity import invitations, services
from identity.forms import PasswordChangeForm, SetPasswordForm
from identity.rules import check_own_admin_access

User = get_user_model()
PASSWORD = "a-long-passphrase"
NEW_PASSWORD = "another-long-passphrase"


@pytest.fixture
def admin(db):
    return User.objects.create_user("admin@example.com", "Admin", PASSWORD, is_admin=True)


@pytest.fixture
def ada(db):
    return User.objects.create_user("ada@example.com", "Ada", PASSWORD)


@pytest.fixture
def admin_client(client, admin):
    client.force_login(admin)
    return client


def sign_in(client, email, password=PASSWORD, **extra):
    return client.post(reverse("login"), {"username": email, "password": password, **extra})


def link_in(message):
    return re.search(r"https?://testserver(/password-reset/\S+/\S+/)", message.body)[1]


def set_password_from(client, message, password=NEW_PASSWORD):
    form_page = client.get(link_in(message), follow=True)
    url = form_page.redirect_chain[-1][0]
    return client.post(url, {"new_password1": password, "new_password2": password})


# UC-1: sign in


def test_valid_credentials_open_the_dashboard(client, ada):
    assert sign_in(client, "ADA@example.com").url == reverse("dashboard")
    assert "Welcome, Ada" in client.get(reverse("dashboard")).content.decode()


def test_sign_in_failures_are_indistinguishable(client, ada):
    User.objects.create_user("gone@example.com", "Gone", PASSWORD, is_active=False)
    errors = [
        sign_in(client, email, password).context["form"].non_field_errors()
        for email, password in [
            ("ada@example.com", "wrong"),
            ("nobody@example.com", PASSWORD),
            ("gone@example.com", PASSWORD),
        ]
    ]
    assert errors == [["The email or password is incorrect."]] * 3
    assert "_auth_user_id" not in client.session


def test_sign_in_returns_to_requested_page_but_not_to_other_sites(client, ada):
    assert sign_in(client, ada.email, next="/profile/").url == "/profile/"
    client.logout()
    assert sign_in(client, ada.email, next="https://evil.example/").url == reverse("dashboard")


def test_sign_out(client, ada):
    client.force_login(ada)
    client.post(reverse("logout"))
    assert client.get(reverse("dashboard")).status_code == 302


# FR-1: password reset and profile


def test_password_reset(client, ada, mailoutbox):
    client.post(reverse("password_reset"), {"email": "Ada@example.com"})
    assert set_password_from(client, mailoutbox[0]).url == reverse("login")
    assert sign_in(client, ada.email, NEW_PASSWORD).status_code == 302
    client.logout()
    assert "no longer works" in client.get(link_in(mailoutbox[0])).content.decode()


def test_password_reset_does_not_reveal_accounts(client, ada, mailoutbox):
    User.objects.create_user("gone@example.com", "Gone", PASSWORD, is_active=False)
    for email in ("nobody@example.com", "gone@example.com", ada.email):
        response = client.post(reverse("password_reset"), {"email": email})
        assert response.url == reverse("password_reset_done")
    assert [message.to for message in mailoutbox] == [[ada.email]]


def test_profile_changes_only_the_name(client, ada):
    client.force_login(ada)
    client.post(
        reverse("profile"), {"name": "Ada L", "email": "new@example.com", "is_admin": "on"}
    )
    ada.refresh_from_db()
    assert (ada.name, ada.email, ada.is_admin) == ("Ada L", "ada@example.com", False)


def test_change_password_requires_the_old_one(client, ada):
    client.force_login(ada)
    data = {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
    client.post(reverse("password_change"), {"old_password": "wrong", **data})
    ada.refresh_from_db()
    assert ada.check_password(PASSWORD)
    client.post(reverse("password_change"), {"old_password": PASSWORD, **data})
    ada.refresh_from_db()
    assert ada.check_password(NEW_PASSWORD)


def test_sign_out_after_the_session_ended(client, db):
    assert client.post(reverse("logout")).url == reverse("login")


def test_suspended_user_cannot_use_a_password_link(client, ada, mailoutbox):
    client.post(reverse("password_reset"), {"email": ada.email})
    form_url = client.get(link_in(mailoutbox[0])).url
    User.objects.filter(pk=ada.pk).update(is_active=False)
    assert "no longer works" in client.get(link_in(mailoutbox[0])).content.decode()
    client.post(form_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
    ada.refresh_from_db()
    assert ada.check_password(PASSWORD)


@pytest.mark.parametrize("form_class", [SetPasswordForm, PasswordChangeForm])
def test_saving_a_password_keeps_simultaneous_admin_changes(ada, form_class):
    User.objects.filter(pk=ada.pk).update(is_active=False, email="new@example.com")
    data = {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
    form = form_class(ada, {"old_password": PASSWORD, **data})  # ada is a stale copy
    assert form.is_valid()
    form.save()
    ada.refresh_from_db()
    assert ada.check_password(NEW_PASSWORD)
    assert (ada.is_active, ada.email) == (False, "new@example.com")


def test_password_cannot_be_the_users_name(db):
    user = User.objects.create_user("bart@example.com", "Bartholomew Smith")
    data = dict.fromkeys(("new_password1", "new_password2"), "Bartholomew Smith")
    assert not SetPasswordForm(user, data).is_valid()


# UC-2: manage users


def test_admin_creates_user_who_chooses_a_password(admin_client, mailoutbox):
    admin_client.post(reverse("user_create"), {"name": "Bob", "email": "Bob@Example.com"})
    bob = User.objects.get(email="bob@example.com")
    assert not bob.has_usable_password() and not bob.is_admin
    admin_client.logout()
    set_password_from(admin_client, mailoutbox[0])
    assert sign_in(admin_client, bob.email, NEW_PASSWORD).url == reverse("dashboard")


def test_user_without_a_password_can_request_a_new_link(client, db, mailoutbox):
    User.objects.create_user("bob@example.com", "Bob")
    client.post(reverse("password_reset"), {"email": "bob@example.com"})
    assert len(mailoutbox) == 1


def test_user_is_kept_when_the_invitation_cannot_be_sent(admin_client, monkeypatch):
    def fail(*args, **kwargs):
        raise ConnectionRefusedError

    monkeypatch.setattr(invitations, "send_mail", fail)
    response = admin_client.post(
        reverse("user_create"), {"name": "Bob", "email": "bob@example.com"}, follow=True
    )
    assert "could not be sent" in response.content.decode()
    assert User.objects.filter(email="bob@example.com").exists()


def test_admin_edits_user(admin_client, ada):
    edit(
        admin_client,
        reverse("user_edit", args=[ada.pk]),
        {"name": "Ada L", "email": "Ada.L@example.com", "is_admin": "on"},
    )
    ada.refresh_from_db()
    assert (ada.name, ada.email, ada.is_admin) == ("Ada L", "ada.l@example.com", True)


def test_correcting_an_invited_users_email_sends_a_new_link(admin_client, mailoutbox):
    admin_client.post(reverse("user_create"), {"name": "Bob", "email": "bob@exmaple.com"})
    url = reverse("user_edit", args=[User.objects.get(name="Bob").pk])
    data = {"name": "Bob", "email": "bob@example.com"}
    response = edit(admin_client, url, data, follow=True)
    assert "emailed a new sign-in link" in response.content.decode()
    edit(admin_client, url, {**data, "name": "Bobby"})  # same email, so no new link
    assert [message.to for message in mailoutbox] == [["bob@exmaple.com"], ["bob@example.com"]]
    admin_client.logout()
    assert "no longer works" in admin_client.get(link_in(mailoutbox[0])).content.decode()
    set_password_from(admin_client, mailoutbox[1])
    assert sign_in(admin_client, "bob@example.com", NEW_PASSWORD).url == reverse("dashboard")


def test_changing_the_email_of_a_user_with_a_password_sends_nothing(
    admin_client, ada, mailoutbox
):
    data = {"name": "Ada", "email": "new@example.com"}
    edit(admin_client, reverse("user_edit", args=[ada.pk]), data)
    ada.refresh_from_db()
    assert ada.email == "new@example.com"
    assert mailoutbox == []


def test_duplicate_email_is_refused(admin_client, admin, ada):
    data = {"name": "Other", "email": "ADA@example.com", "is_admin": "on"}
    for url in (reverse("user_create"), reverse("user_edit", args=[admin.pk])):
        response = edit(admin_client, url, data)
        assert "email" in response.context["form"].errors
    assert User.objects.count() == 2


def test_suspending_ends_the_session_and_reactivating_restores_access(client, admin, ada):
    client.force_login(ada)
    services.set_user_active(admin, ada.pk, is_active=False)
    assert client.get(reverse("dashboard")).status_code == 302
    services.set_user_active(admin, ada.pk, is_active=True)
    assert client.get(reverse("dashboard")).status_code == 302  # the old session stays ended
    assert sign_in(client, ada.email).url == reverse("dashboard")


def test_suspend_and_reactivate_buttons(admin_client, ada):
    for name, expected in (("user_suspend", False), ("user_reactivate", True)):
        url = reverse(name, args=[ada.pk])
        assert admin_client.get(url).url == reverse("user_edit", args=[ada.pk])
        ada.refresh_from_db()
        assert ada.is_active is not expected  # GET changes nothing
        admin_client.post(url)
        ada.refresh_from_db()
        assert ada.is_active is expected


def test_user_list_search(admin_client, ada):
    def names(query):
        response = admin_client.get(reverse("user_list"), {"q": query})
        return [user.name for user in response.context["page"]]

    assert names("") == ["Ada", "Admin"]
    assert names("ADA@") == ["Ada"]
    assert names("nobody") == []


# Admin lockout


def test_own_admin_access_rule():
    check_own_admin_access(is_self=True, is_admin=True, is_active=True)
    check_own_admin_access(is_self=False, is_admin=False, is_active=False)
    for is_admin, is_active in ((False, True), (True, False)):
        with pytest.raises(ValidationError):
            check_own_admin_access(is_self=True, is_admin=is_admin, is_active=is_active)


def test_admin_cannot_lock_themselves_out(admin_client, admin):
    admin_client.post(reverse("user_suspend", args=[admin.pk]))
    page = reverse("user_edit", args=[admin.pk])
    response = edit(admin_client, page, {"name": "Admin", "email": admin.email})
    assert "remove your own administrator role" in response.content.decode()
    admin.refresh_from_db()
    assert admin.is_active and admin.is_admin


def test_admin_demoted_during_a_request_is_refused(admin, ada):
    User.objects.filter(pk=admin.pk).update(is_admin=False)
    assert admin.is_admin  # stale copy, as in a simultaneous request
    with pytest.raises(PermissionDenied):
        services.set_user_active(admin, ada.pk, is_active=False)


# Denied access

ADMIN_PAGES = [
    ("get", "user_list", False),
    ("get", "user_create", False),
    ("post", "user_create", False),
    ("get", "user_edit", True),
    ("post", "user_edit", True),
    ("post", "user_suspend", True),
    ("post", "user_reactivate", True),
]


@pytest.mark.parametrize("method, name, has_target", ADMIN_PAGES)
def test_user_management_is_admin_only(client, admin, ada, method, name, has_target):
    url = reverse(name, args=[admin.pk] if has_target else [])
    data = {"name": "Hacked", "email": "hacked@example.com"}

    response = getattr(client, method)(url, data)
    assert response.status_code == 302 and response.url.startswith(reverse("login"))

    client.force_login(ada)
    assert getattr(client, method)(url, data).status_code == 403

    admin.refresh_from_db()
    assert admin.is_active and admin.name == "Admin"
    assert User.objects.count() == 2


@pytest.mark.parametrize("name", ["dashboard", "profile", "password_change"])
def test_personal_pages_require_sign_in(client, name):
    assert client.get(reverse(name)).url.startswith(reverse("login"))


def test_services_refuse_non_admins(ada):
    user_data = {"name": "X", "email": "x@example.com", "is_admin": True}
    for actor in (ada, AnonymousUser()):
        for action in (
            lambda: services.list_users(actor),
            lambda: services.get_user(actor, ada.pk),
            lambda: services.create_user(actor, **user_data, build_absolute_uri=str),
            lambda: services.update_user(
                actor, ada.pk, **user_data, build_absolute_uri=str
            ),
            lambda: services.set_user_active(actor, ada.pk, is_active=False),
        ):
            with pytest.raises(PermissionDenied):
                action()


def test_password_rules_are_shown_as_a_list(as_user, student):
    page = as_user(student).get(reverse("password_change")).content.decode()
    assert "<ul><li>" in page and "&lt;ul" not in page
