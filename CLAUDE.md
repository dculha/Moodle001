# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

A Moodle-like LMS built from scratch as a solo university project, one milestone at a time. Architectural and scope decisions are made together with the user: propose, get agreement, then implement.

## Commands

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # set up
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser                                  # first LMS administrator
.venv/bin/python manage.py runserver                                        # emails print here
.venv/bin/pytest                                                            # all tests
.venv/bin/pytest tests/test_foundation.py::test_home_page_loads             # one test
.venv/bin/python manage.py makemigrations --check --dry-run                 # missing migrations?
```

PostgreSQL 17 must be running locally with a role `lms` (password `lms`, `CREATEDB` so tests can create their database) that owns a database `lms`. Settings are overridden with `LMS_*` environment variables; see `config/settings.py`. `LMS_SECRET_KEY` is mandatory when `LMS_DEBUG=0`.

## Architecture

A modular monolith with server-rendered pages. `docs/` is the source of truth: `requirements.md` (scope), `use-cases.md` (acceptance criteria and agreed rules), `domain-model.md` (entities and invariants), `architecture.md` (modules, layers, decisions). Update these when a decision changes.

- Each module is a Django app. `identity`, `files`, `courses` and `assignments` exist so far; `grading` is planned. Dependencies go one way, as listed in `architecture.md`.
- Permission checks and transactions belong in the application layer, not in views or templates. Domain rules are plain functions or classes testable without a database.
- `LoginRequiredMiddleware` protects every page; mark public views with `login_not_required`. Role checks go through `identity/policy.py`, called from each app's `services.py`; domain rules go in `rules.py`.
- Anything inside a course goes through `courses/policy.py`: `require_view`, `require_manage` or, for writes, `require_change` inside a transaction (it locks the course and refuses archived ones). Users who may not see a course get 404, not 403.
- In `courses`, sections and items live in `content.py` and `content_views.py`; courses and enrolment in `services.py` and `views.py`.
- Lower modules never import higher ones. They expose hooks (`courses/hooks.py`, `assignments/hooks.py`) that higher modules register with in `AppConfig.ready()`.
- An assignment is a `CourseItem` plus an `Assignment` row, and its URLs use the item's ID. Student actions start with `courses.policy.require_student`.
- Store uploads inside `files.services.file_transaction()` and serve them only with `files.services.download()` after a permission check. `media/` is private and must never be published by a web server.
- Shared test fixtures are in `tests/conftest.py`. Never run two `pytest` processes at once: they share one test database.
- `identity.User` signs in by email, case-insensitively. `is_admin` is the LMS administrator role; `is_superuser` is only Django's own flag. Teacher and student are per-course roles and never belong on `User`. Suspend users with `is_active=False` rather than deleting them.

A milestone is done when its acceptance criteria have automated tests, including tests for denied access.
