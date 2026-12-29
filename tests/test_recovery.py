"""NFR-4 and NFR-5: work survives a crash, and a backup can be restored."""

import getpass
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest
import requests
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.utils import timezone
from helpers import url

from assignments import services as assignment_services
from assignments.models import Submission
from courses import content
from courses.models import Enrolment
from grading import services as grading_services

pytestmark = pytest.mark.django_db(transaction=True)
PDF = b"%PDF-1.7 work"


@pytest.fixture
def assignment(teacher, course):
    section = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    return assignment_services.add_assignment(
        teacher,
        course.pk,
        section_id=section.pk,
        title="Essay",
        is_visible=True,
        instructions="",
        due_at=timezone.now() + timedelta(hours=1),
        max_points=20,
        accepts_late=False,
    )


@pytest.fixture
def env(upload_folder):
    """For separate processes that use the test's database and uploads."""
    return os.environ | {
        "LMS_DB_NAME": connection.settings_dict["NAME"],
        "LMS_MEDIA_ROOT": str(upload_folder),
        "LMS_DEBUG": "1",
    }


# NFR-4


@contextmanager
def running_site(env):
    """The site on Gunicorn in its own process group, killed without warning."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{free.getsockname()[1]}"
    server = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "config.wsgi", "--log-level=error"],
        cwd=settings.BASE_DIR,
        env=env | {"LMS_BIND": address, "LMS_WORKERS": "1"},
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                requests.get(f"http://{address}/", timeout=5)
                break
            except requests.ConnectionError:
                assert server.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
        yield f"http://{address}"
    finally:
        os.killpg(server.pid, signal.SIGKILL)
        server.wait()


def test_confirmed_work_survives_a_crash(client, student, course, assignment, env):
    client.force_login(student)
    browser = requests.Session()
    browser.cookies.set("sessionid", client.cookies["sessionid"].value)
    ids = course.pk, assignment.item_id
    with running_site(env) as site:
        form = browser.get(site + url("submit", *ids)).text
        token = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', form)[1]
        response = browser.post(
            site + url("submit", *ids),
            data={"csrfmiddlewaretoken": token, "text": "My essay"},
            files={"file": ("work.pdf", PDF)},
        )
        assert "Your work was submitted." in response.text
    with running_site(env) as site:
        assert "My essay" in browser.get(site + url("assignment_detail", *ids)).text
        work = Submission.objects.get()
        page = url("submission_download", *ids, work.pk)
        assert browser.get(site + page).content == PDF


# NFR-5


def run_script(name, *args, env):
    connection.close()  # the backup insists that nothing else uses the database
    return subprocess.run(
        [sys.executable, settings.BASE_DIR / "scripts" / name, *args],
        env=env,
        capture_output=True,
        text=True,
    )


def connect(name, **options):
    db = connection.settings_dict
    defaults = {
        "user": db["USER"],
        "password": db["PASSWORD"],
        "host": db["HOST"],
        "port": db["PORT"],
        "autocommit": True,
    }
    return psycopg.connect(dbname=name, **defaults | options)


def read_database(name):
    """Every row of every table, and where each ID sequence is."""
    with connect(name) as other:
        tables = other.execute(
            "select tablename from pg_tables where schemaname = 'public'"
        ).fetchall()
        rows = {
            table: sorted(
                row for (row,) in other.execute(f'select t::text from "{table}" t').fetchall()
            )
            for (table,) in tables
        }
        sequences = other.execute(
            "select sequencename, last_value from pg_sequences order by sequencename"
        ).fetchall()
    return rows, sequences


def read_files(folder):
    return {
        path.relative_to(folder): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def graded_work(teacher, student, course, assignment):
    upload = SimpleUploadedFile("work.pdf", PDF)
    ids = course.pk, assignment.item_id
    work = assignment_services.submit(student, *ids, text="My essay", file=upload)
    enrolment = Enrolment.objects.get(user=student)
    seen = grading_services.get_student_work(teacher, *ids, enrolment.pk).version
    grading_services.save_grade(
        teacher,
        *ids,
        enrolment.pk,
        points=Decimal("17.5"),
        feedback="Good",
        seen_version=seen,
    )
    return work


@pytest.fixture
def backup(graded_work, env, tmp_path_factory):
    folder = tmp_path_factory.mktemp("backups") / "first"
    result = run_script("backup.py", folder, env=env)
    assert result.returncode == 0, result.stderr
    return folder


@pytest.fixture
def new_place(env, tmp_path_factory):
    """A database that does not exist yet and a folder that does not either."""
    name = f"{env['LMS_DB_NAME']}_restored"

    def drop():
        with connect("postgres") as other:
            other.execute(f'drop database if exists "{name}"')

    drop()
    media = tmp_path_factory.mktemp("restored") / "media"
    yield env | {"LMS_DB_NAME": name, "LMS_MEDIA_ROOT": str(media)}
    drop()


def test_backup_can_be_restored(backup, env, new_place, upload_folder):
    result = run_script("restore.py", backup, env=new_place)
    assert result.returncode == 0, result.stderr
    rows, sequences = read_database(new_place["LMS_DB_NAME"])
    assert (rows, sequences) == read_database(env["LMS_DB_NAME"])
    assert len(rows["grading_grade"]) == len(rows["files_storedfile"]) == 1
    restored = read_files(type(upload_folder)(new_place["LMS_MEDIA_ROOT"]))
    assert restored == read_files(upload_folder) and list(restored.values()) == [PDF]
    # The site accepts the restored database.
    check = subprocess.run(
        [sys.executable, "manage.py", "migrate", "--check"], cwd=settings.BASE_DIR, env=new_place
    )
    assert check.returncode == 0


def test_backup_is_private(backup):
    for path in [backup, *backup.rglob("*")]:
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)


def test_backup_needs_the_site_stopped(db, env, tmp_path):
    with connect(env["LMS_DB_NAME"]):
        result = run_script("backup.py", tmp_path / "new", env=env)
    assert result.returncode != 0 and "Stop the site" in result.stderr
    assert not (tmp_path / "new").exists()


def test_backup_notices_other_database_users(db, env, tmp_path):
    """PostgreSQL shows less about the connections of other roles."""
    try:
        other = connect(env["LMS_DB_NAME"], user=getpass.getuser())
    except psycopg.OperationalError:
        pytest.skip("needs a PostgreSQL role named after the account running the tests")
    with other:
        result = run_script("backup.py", tmp_path / "new", env=env)
    assert result.returncode != 0 and "Stop the site" in result.stderr
    assert not (tmp_path / "new").exists()


def test_finder_files_do_not_spoil_a_backup(
    graded_work, env, new_place, upload_folder, tmp_path_factory
):
    (upload_folder / ".DS_Store").write_bytes(b"Finder")
    folder = tmp_path_factory.mktemp("backups") / "first"
    result = run_script("backup.py", folder, env=env)
    assert result.returncode == 0, result.stderr
    (folder / "media" / ".DS_Store").write_bytes(b"Finder")
    result = run_script("restore.py", folder, env=new_place)
    assert result.returncode == 0, result.stderr
    restored = read_files(type(upload_folder)(new_place["LMS_MEDIA_ROOT"]))
    assert list(restored.values()) == [PDF]


def test_backup_never_replaces_another(backup, env):
    before = read_files(backup)
    result = run_script("backup.py", backup, env=env)
    assert result.returncode != 0 and "already exists" in result.stderr
    assert read_files(backup) == before


def test_backup_reports_missing_uploads(graded_work, env, tmp_path_factory):
    (settings.MEDIA_ROOT / graded_work.file.file.name).unlink()
    folder = tmp_path_factory.mktemp("backups") / "first"
    result = run_script("backup.py", folder, env=env)
    assert result.returncode != 0 and graded_work.file.file.name in result.stderr


def test_restore_never_overwrites(backup, env, new_place, upload_folder):
    before = read_database(env["LMS_DB_NAME"]), read_files(upload_folder)
    for target in (
        env,
        new_place | {"LMS_DB_NAME": env["LMS_DB_NAME"]},
        new_place | {"LMS_MEDIA_ROOT": env["LMS_MEDIA_ROOT"]},
    ):
        result = run_script("restore.py", backup, env=target)
        assert result.returncode != 0 and "is not empty" in result.stderr
    assert (read_database(env["LMS_DB_NAME"]), read_files(upload_folder)) == before


def test_restore_refuses_a_linked_folder(backup, new_place, tmp_path):
    disk = tmp_path / "disk"
    disk.mkdir()
    os.symlink(disk, new_place["LMS_MEDIA_ROOT"])
    result = run_script("restore.py", backup, env=new_place)
    assert result.returncode != 0 and "is a link" in result.stderr
    with connect("postgres") as other:
        found = other.execute(
            "select 1 from pg_database where datname = %s", [new_place["LMS_DB_NAME"]]
        ).fetchone()
    assert found is None and not any(disk.iterdir())


def test_restore_says_when_only_the_files_are_left(backup, new_place, tmp_path):
    """Here something is saved in the uploads folder while pg_restore runs."""
    tool = tmp_path / "pg_restore"
    tool.write_text(
        f'#!/bin/sh\n"{shutil.which("pg_restore")}" "$@" || exit 1\n'
        'mkdir "$LMS_MEDIA_ROOT" && touch "$LMS_MEDIA_ROOT/new"\n'
    )
    tool.chmod(0o700)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    result = run_script("restore.py", backup, env=new_place | {"PATH": path})
    media = new_place["LMS_MEDIA_ROOT"]
    assert result.returncode != 0 and "Nothing was restored" not in result.stderr
    assert f"still in {media}.partial" in result.stderr
    assert len(read_database(new_place["LMS_DB_NAME"])[0]["files_storedfile"]) == 1
    assert list(read_files(type(tmp_path)(f"{media}.partial")).values()) == [PDF]


def test_git_ignores_the_restored_uploads():
    """They are private, and the repository is public."""
    readme = (settings.BASE_DIR / "README.md").read_text()
    folder = re.search(r'LMS_MEDIA_ROOT="\$PWD/(\w+)"', readme)[1]
    for name in ("media", folder, f"{folder}.partial"):
        ignored = subprocess.run(
            ["git", "check-ignore", "--quiet", f"{name}/work.pdf"], cwd=settings.BASE_DIR
        )
        assert ignored.returncode == 0, name


@pytest.mark.parametrize("damage", ["changed", "removed", "added", "incomplete"])
def test_damaged_backup_is_refused(backup, new_place, damage):
    upload = next(path for path in (backup / "media").rglob("*") if path.is_file())
    if damage == "changed":
        upload.write_bytes(b"%PDF-1.7 WORK")
    elif damage == "removed":
        upload.unlink()
    elif damage == "added":
        (backup / "media" / "extra").write_bytes(b"x")
    else:
        (backup / "manifest.json").unlink()
    result = run_script("restore.py", backup, env=new_place)
    assert result.returncode != 0 and "Nothing was restored" in result.stderr
    with connect("postgres") as other:
        found = other.execute(
            "select 1 from pg_database where datname = %s", [new_place["LMS_DB_NAME"]]
        ).fetchone()
    assert found is None and not os.path.exists(new_place["LMS_MEDIA_ROOT"])


def test_failed_restore_leaves_nothing_behind(backup, new_place):
    """Even if the dump itself cannot be read."""
    dump = backup / "database.dump"
    dump.write_bytes(dump.read_bytes()[:2000])
    manifest = json.loads((backup / "manifest.json").read_text())
    manifest["checksums"]["database.dump"] = hashlib.sha256(dump.read_bytes()).hexdigest()
    (backup / "manifest.json").write_text(json.dumps(manifest))
    result = run_script("restore.py", backup, env=new_place)
    assert result.returncode != 0 and "pg_restore failed" in result.stderr
    assert read_database(new_place["LMS_DB_NAME"])[0] == {}
    media = new_place["LMS_MEDIA_ROOT"]
    assert not os.path.exists(media) and not os.path.exists(f"{media}.partial")
