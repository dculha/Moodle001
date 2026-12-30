# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

A Moodle-like LMS built from scratch as a solo university project, one milestone at a time. Architectural and scope decisions are made together with the user: propose, get agreement, then implement.

## Commands

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # set up
.venv/bin/playwright install --only-shell chromium firefox webkit           # for the browser tests
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser                                  # first LMS administrator
.venv/bin/python manage.py runserver                                        # emails print here
.venv/bin/python manage.py send_emails                                      # queued emails, needed when LMS_DEBUG=0
.venv/bin/pytest                                                            # all tests
.venv/bin/pytest tests/test_foundation.py::test_home_page_loads             # one test
.venv/bin/python manage.py makemigrations --check --dry-run                 # missing migrations?
.venv/bin/python loadtest/run.py                                            # load test, run by hand
```

PostgreSQL 17 must be running locally with a role `lms` (password `lms`, `CREATEDB` so tests can create their database) that owns a database `lms`. Settings are overridden with `LMS_*` environment variables; see `config/settings.py`. When `LMS_DEBUG=0`, `LMS_SECRET_KEY` is mandatory, and so is `LMS_SITE_URL` unless the first of `LMS_ALLOWED_HOSTS` is the public address.

## Architecture

A modular monolith with server-rendered pages. `docs/` is the source of truth: `requirements.md` (scope), `use-cases.md` (acceptance criteria and agreed rules), `domain-model.md` (entities and invariants), `architecture.md` (modules, layers, decisions), `quality-report.md` (measured results). Update these when a decision changes.

- Each module is a Django app. They are `audit`, `identity`, `files`, `courses`, `announcements`, `forums`, `assignments`, `quizzes`, `grading`, `deadlines`, `completion` and `notifications`. Dependencies go one way, as listed in `architecture.md`.
- Permission checks and transactions belong in the application layer, not in views or templates. Domain rules are plain functions or classes testable without a database.
- `LoginRequiredMiddleware` protects every page; mark public views with `login_not_required`. Role checks go through `identity/policy.py`, called from each app's `services.py`; domain rules go in `rules.py`.
- Anything inside a course goes through `courses/policy.py`: `require_view`, `require_manage` or, for writes, `require_change` inside a transaction (it locks the course and refuses archived ones). Users who may not see a course get 404, not 403.
- In `courses`, sections and items live in `content.py` and `content_views.py`; courses and enrolment in `services.py` and `views.py`.
- Copying a course is in `courses/copying.py`. A module that adds data to a course's content must copy it through `courses.hooks.course_copied`; never copy anything about people.
- Lower modules never import higher ones. They expose hooks (`courses/hooks.py`, `assignments/hooks.py`) that higher modules register with in `AppConfig.ready()`.
- An assignment is a `CourseItem` plus an `Assignment` row, and its URLs use the item's ID. Student actions start with `courses.policy.require_student`.
- A quiz is a `CourseItem` plus a `Quiz` row, like an assignment. Only `quizzes.services.list_questions` and `get_question` return correct answers, and both require `require_manage`. Never send students `Option.is_correct` or accepted short answers: their pages use `StudentQuestion`, and `get_attempt` adds correct answers only after the due date.
- `Attempt.points` is stored. Anything that changes how answers are scored must call `_score_again`.
- A `Grade` belongs to an enrolment and an assignment, not to a submission. Quiz scores are not grades; the gradebook reads them through `quizzes.services.get_course_results`. Never show a student a grade without `released_at`.
- `grading.GradeCategory` weighs the course total; `courses.Category` groups courses. Calculate totals only with `_get_total`, so that teachers and students see the same.
- Forum pages go through `forums.services`, which gives 404 while the course's forum is off. Deleting a reply must clear its text. Only authors edit posts.
- `grading/export.py` writes the gradebook to Excel from `get_gradebook`, never with its own totals. Write every text with `_add_text`, or a name can become a formula.
- `completion.Tick` holds only what students mark by hand. Whether an assignment or quiz is done is worked out from submissions and attempts, never stored.
- Changes to grades, roles, enrolments and account status must call `audit.services.record` in the same transaction, only when something changed. Never log feedback or forum text. Log pages must show who someone is by more than their name, which users can change.
- Store uploads inside `files.services.file_transaction()` and serve them only with `files.services.download()` after a permission check. `media/` is private and must never be published by a web server.
- Shared test fixtures are in `tests/conftest.py`. Two `pytest` processes at once need different `LMS_DB_NAME` values, or they clash over one test database; the named database need not exist.
- `tests/test_core_flow.py` runs the core flow in a real browser. Create its data before Playwright starts, because Django refuses database access while it runs.
- `identity.User` signs in by email, case-insensitively. `is_admin` is the LMS administrator role; `is_superuser` is only Django's own flag. Teacher and student are per-course roles and never belong on `User`. Suspend users with `is_active=False` rather than deleting them.
- Forms that edit shared data use `EditMixin`: call `form.track(values)` in the view, pass `form.form_version` to the service, and call `identity.editing.check_version` there after locking. Tests send such forms with `helpers.edit`.
- Adding many users is in `courses/importing.py`. `plan_import` decides everything, for the preview and again when saving; never save what the preview did not show. Emails to many people are queued, never sent by the page.
- Password reset emails go through `identity/password_reset.py`. Queue every request, with or without an account, and never store a link.
- Notification emails never contain points, feedback or announcement text. Check access and settings when sending, not when queueing.
- Tests that use the `browser_name` fixture run in Chromium, Firefox and WebKit. WebKit reaches links with Alt+Tab. It scrolls to a focused field, and focuses the `autofocus` field of a new page, a moment late, so wait for those. Focus itself moves at once when a key is pressed.
- `.github/workflows/tests.yml` runs all tests on GitHub, split by browser name, so keep browser names out of other tests. Pin actions to a commit, and never give the workflow secrets or write access.
- New pages belong in the list in `tests/test_accessibility.py`. Give wide tables `table-responsive position-relative`, and keep links off grey backgrounds: Bootstrap's blue is too pale there.
- `scripts/backup.py` and `scripts/restore.py` must keep refusing to overwrite data.

A milestone is done when its acceptance criteria have automated tests, including tests for denied access.
