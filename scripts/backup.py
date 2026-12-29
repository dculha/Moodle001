"""Back up the database and the uploaded files. Stop the site first.

    .venv/bin/python scripts/backup.py            # into backups/<date and time>
    .venv/bin/python scripts/backup.py FOLDER     # into a new folder

Uses the same LMS_* environment variables as the site.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psycopg

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from config import settings  # noqa: E402

DUMP = "database.dump"
MEDIA = "media"
MANIFEST = "manifest.json"  # written last, so a backup without it is incomplete


class BackupError(Exception):
    pass


def connect(database=None):
    db = settings.DATABASES["default"]
    return psycopg.connect(
        dbname=database or db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        host=db["HOST"],
        port=db["PORT"],
        autocommit=True,
    )


def run_tool(*command):
    """Run a PostgreSQL tool. The password goes through the environment, because
    other users of the computer can see command lines."""
    db = settings.DATABASES["default"]
    env = os.environ | {
        "PGHOST": db["HOST"],
        "PGPORT": str(db["PORT"]),
        "PGUSER": db["USER"],
        "PGPASSWORD": db["PASSWORD"],
    }
    try:
        subprocess.run(command, env=env, check=True)
    except FileNotFoundError:
        raise BackupError(f"{command[0]} is not installed or not on the PATH.") from None
    except subprocess.CalledProcessError:
        raise BackupError(f"{command[0]} failed, see the message above.") from None


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def list_files(folder):
    """All files, except those that Finder on a Mac adds to folders it shows."""
    return sorted(
        path for path in folder.rglob("*") if path.is_file() and path.name != ".DS_Store"
    )


def check_site_is_stopped():
    # PostgreSQL hides the backend_type of other roles' connections, but not their
    # user. Its own maintenance, such as autovacuum, has no user.
    with connect() as connection:
        others = connection.execute(
            "select count(*) from pg_stat_activity"
            " where datname = current_database() and pid <> pg_backend_pid()"
            " and usesysid is not null"
        ).fetchone()[0]
    if others:
        raise BackupError(
            f"{others} other connection(s) are using the database. Stop the site and close "
            "other database programs first."
        )


def find_missing_files(copied):
    """Files the database refers to that were not in the uploads folder."""
    with connect() as connection:
        rows = connection.execute("select file from files_storedfile").fetchall()
    return sorted({name for (name,) in rows} - set(copied))


def create_backup(target):
    check_site_is_stopped()
    media = Path(settings.MEDIA_ROOT)
    os.umask(0o077)  # private work and password hashes: for this account only
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.mkdir()
    except FileExistsError:
        raise BackupError(f"{target} already exists. Choose a new folder.") from None

    run_tool(
        "pg_dump",
        "--format=custom",
        f"--file={target / DUMP}",
        settings.DATABASES["default"]["NAME"],
    )
    (target / MEDIA).mkdir()
    checksums = {DUMP: checksum(target / DUMP)}
    uploads = [path.relative_to(media).as_posix() for path in list_files(media)]
    for name in uploads:
        copy = target / MEDIA / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(media / name, copy)
        checksums[f"{MEDIA}/{name}"] = checksum(copy)
    missing = find_missing_files(uploads)

    created_at = datetime.now().astimezone().isoformat(timespec="seconds")
    manifest = {"created_at": created_at, "checksums": checksums}
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2))
    return len(uploads), missing


def main():
    if len(sys.argv) > 2 or sys.argv[1:2] in (["-h"], ["--help"]):
        sys.exit(__doc__)
    default = BASE_DIR / "backups" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    target = Path(sys.argv[1]) if len(sys.argv) == 2 else default
    try:
        count, missing = create_backup(target.resolve())
    except (BackupError, OSError, psycopg.Error) as error:
        sys.exit(f"The backup failed: {error}")
    print(f"Saved the database and {count} uploaded file(s) in {target}")
    if missing:
        sys.exit(
            f"Warning: {len(missing)} file(s) known to the database are missing from the "
            "uploads folder, so they are not in the backup:\n" + "\n".join(missing)
        )


if __name__ == "__main__":
    main()
