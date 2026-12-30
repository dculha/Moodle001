import time

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.urls import reverse


def make_user(name, **extra):
    return get_user_model().objects.create_user(f"{name.lower()}@example.com", name, **extra)


def url(name, *args):
    return reverse(name, args=args)


def edit(client, address, data, **options):
    """Open a page for editing and send its form, as a browser does."""
    version = client.get(address).context["form"].form_version
    if version is not None:  # pages for new things have none
        data = data | {"form_version": version}
    return client.post(address, data, **options)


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
    pytest.fail("The action did not wait for the lock.")
