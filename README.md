# LMS

[![Tests](https://github.com/dculha/Moodle001/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/dculha/Moodle001/actions/workflows/tests.yml)

A learning management system similar to Moodle, built from scratch with Django as a university project. Admins create courses, teachers add content and assignments, students hand in work, teachers grade it, and students see their grades.

## Set up

You need Python 3.13 and PostgreSQL 17. On a Mac: `brew install python@3.13 postgresql@17 && brew services start postgresql@17`. On Ubuntu, install PostgreSQL from its own package repository:

```bash
sudo apt-get install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
sudo apt-get install -y postgresql-17
```

If another PostgreSQL version is already installed, version 17 gets a different port: find it with `pg_lsclusters` and set `LMS_DB_PORT`.

Then create the database and install the packages. On Ubuntu, write `sudo -u postgres psql` instead of `psql`, and add `-p` with the port if it is not 5432.

```bash
psql postgres -c "create role lms login createdb password 'lms'"
psql postgres -c "create database lms owner lms"

python3.13 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/playwright install --only-shell chromium firefox webkit   # for the browser tests, about 800 MB
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser           # the first administrator
```

## Run

```bash
.venv/bin/python manage.py runserver
```

Open http://localhost:8000 and sign in. Emails, such as the link for a new user to choose a password, are printed in the terminal.

After updating the code, run `migrate` again.

## Test

```bash
.venv/bin/pytest                         # everything except the load test
.venv/bin/pytest -k "not firefox and not webkit"   # faster: browser tests in Chromium only
.venv/bin/python loadtest/run.py         # 50 simultaneous users, about 1.5 minutes
```

GitHub runs everything except the load test after each push, on Linux.

Results against the quality targets are in [docs/quality-report.md](docs/quality-report.md).

## Back up and restore

**Stop the site and `send_emails` first**, so that the database and the uploaded files match.

```bash
.venv/bin/python scripts/backup.py
```

This creates a folder such as `backups/2026-12-29_101500`, holding the database, the uploaded files and a list of checksums. Copy it to another disk: a backup on the same disk does not help if the disk fails. It contains private work and password hashes and is **not encrypted**, so keep it somewhere private.

Restoring never overwrites anything. Give it a new database name and a new folder:

```bash
export LMS_DB_NAME=lms_restored LMS_MEDIA_ROOT="$PWD/media_restored"
.venv/bin/python scripts/restore.py backups/2026-12-29_101500
.venv/bin/python manage.py migrate       # if the code is newer than the backup
.venv/bin/python manage.py runserver     # check the result
```

The site uses the restored data for as long as these two variables are set. Settings are not in the backup. If `LMS_SECRET_KEY` changes, everyone has to sign in again and unused password links stop working.

## Run without debug mode

`runserver` is for development only. Gunicorn runs the site for real use:

```bash
export LMS_DEBUG=0 LMS_SECRET_KEY="a long random value" LMS_ALLOWED_HOSTS=example.com
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/gunicorn config.wsgi
```

Password resets, invitations for pasted lists and notifications are emailed by a second command. Keep it running next to the site, with the same variables, or nobody receives them:

```bash
.venv/bin/python manage.py send_emails
```

The mail server is set with `LMS_EMAIL_HOST`, `LMS_EMAIL_PORT`, `LMS_EMAIL_USER`, `LMS_EMAIL_PASSWORD`, `LMS_EMAIL_TLS` and `LMS_EMAIL_FROM`. Links in notifications start with `LMS_SITE_URL`, by default `https://` and the first of `LMS_ALLOWED_HOSTS`. The site does not start if that is `*` or this computer and `LMS_SITE_URL` is not set.

People can then sign in only over HTTPS, which a web server in front of Gunicorn must provide. Setting that up is outside this project so far. When you do, make it add the visitor's address to the `X-Forwarded-For` header and set `LMS_PROXY_COUNT=1`. Otherwise sign-in attempts are limited only per email address, or everyone together counts as one visitor.

## Documentation

- [Requirements](docs/requirements.md)
- [Use cases and agreed rules](docs/use-cases.md)
- [Domain model](docs/domain-model.md)
- [Architecture](docs/architecture.md)
- [Quality report](docs/quality-report.md)
