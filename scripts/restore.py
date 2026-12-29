"""Restore a backup into an empty database and an empty uploads folder.

    .venv/bin/python scripts/restore.py FOLDER

Uses the same LMS_* environment variables as the site. To restore next to the
present data, set LMS_DB_NAME and LMS_MEDIA_ROOT to a new name and folder. A
database that does not exist is created. Nothing is ever overwritten.
"""

import json
import os
import shutil
import sys
from pathlib import Path

import psycopg
from backup import (
    DUMP,
    MANIFEST,
    MEDIA,
    BackupError,
    checksum,
    connect,
    list_files,
    run_tool,
    settings,
)


class UnfinishedRestore(Exception):
    """The database was restored, but the uploaded files are not in place."""


def check_backup(source):
    """Refuse a backup that is incomplete or was damaged."""
    try:
        checksums = json.loads((source / MANIFEST).read_text())["checksums"]
    except (OSError, ValueError, KeyError):
        raise BackupError(f"{source} is not a complete backup.") from None
    present = {
        path.relative_to(source).as_posix(): path
        for path in list_files(source)
        if path != source / MANIFEST
    }
    if present.keys() != checksums.keys():
        raise BackupError("Files were added to or removed from the backup.")
    damaged = [name for name, path in present.items() if checksum(path) != checksums[name]]
    if damaged:
        raise BackupError(f"These files in the backup are damaged: {', '.join(damaged)}")
    return [name.removeprefix(f"{MEDIA}/") for name in checksums if name != DUMP]


def prepare_database():
    """Make sure that the database exists and is empty."""
    name = settings.DATABASES["default"]["NAME"]
    with connect("postgres") as connection:
        exists = connection.execute(
            "select 1 from pg_database where datname = %s", [name]
        ).fetchone()
        if not exists:
            identifier = psycopg.sql.Identifier(name)
            connection.execute(psycopg.sql.SQL("create database {}").format(identifier))
            return
    with connect() as connection:
        tables = connection.execute(
            "select count(*) from pg_tables where schemaname = 'public'"
        ).fetchone()[0]
    if tables:
        raise BackupError(f"The database {name} is not empty. Choose another LMS_DB_NAME.")


def restore_backup(source):
    uploads = check_backup(source)
    media = Path(settings.MEDIA_ROOT)
    if media.is_symlink() or media.is_mount():
        # The restored folder takes the place of this one, which cannot be done here.
        raise BackupError(
            f"{media} is a link or a separate disk. Set LMS_MEDIA_ROOT to a folder inside it."
        )
    if media.exists() and (not media.is_dir() or any(media.iterdir())):
        raise BackupError(f"{media} is not empty. Choose another LMS_MEDIA_ROOT.")
    prepare_database()

    os.umask(0o077)
    partial = media.with_name(f"{media.name}.partial")
    partial.mkdir(parents=True)
    try:
        for name in uploads:
            copy = partial / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / MEDIA / name, copy)
        # All or nothing, so a failure leaves the database empty.
        run_tool(
            "pg_restore",
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            f"--dbname={settings.DATABASES['default']['NAME']}",
            str(source / DUMP),
        )
    except BaseException:
        shutil.rmtree(partial)
        raise
    try:
        partial.replace(media)  # allowed because the folder is missing or empty
    except OSError as error:
        raise UnfinishedRestore(
            f"The database was restored, but the uploaded files are still in {partial}. "
            f"Move them to {media} to finish. The reason: {error}"
        ) from error
    return len(uploads)


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    try:
        count = restore_backup(Path(sys.argv[1]).resolve())
    except (BackupError, OSError, psycopg.Error) as error:
        sys.exit(f"Nothing was restored: {error}")
    except UnfinishedRestore as error:
        sys.exit(str(error))
    name = settings.DATABASES["default"]["NAME"]
    print(f"Restored the database {name} and {count} uploaded file(s) in {settings.MEDIA_ROOT}")


if __name__ == "__main__":
    main()
