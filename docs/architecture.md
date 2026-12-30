# Architecture

## Style

A modular monolith: one application and one relational database, divided internally into modules with clear boundaries. Microservices were rejected because they add deployment and data-consistency work with no benefit for one developer and about 500 users.

## Modules

Each module is a Django app.

| Module | Owns | Depends on |
|---|---|---|
| **Audit** | Log entries | None |
| **Identity** | User, sign-in and its limits, password reset, invitations, check for simultaneous edits | Audit |
| **Files** | StoredFile, upload checks, storage | None |
| **Courses** | Category, Course, Enrolment, Section, CourseItem | Identity, Files, Audit |
| **Announcements** | Announcement | Courses |
| **Forums** | Forum, Discussion, Post | Courses, Audit |
| **Assignments** | Assignment, Submission | Courses, Files, Audit |
| **Quizzes** | Quiz, Question, Option, Attempt, Answer | Courses, Audit |
| **Grading** | Grade, release, weights, course totals | Courses, Assignments, Quizzes, Audit |
| **Deadlines** | Nothing; collects due dates | Courses, Assignments, Quizzes, Grading |
| **Completion** | Tick, progress | Courses, Assignments, Quizzes |
| **Notifications** | Notification, settings for emails | Identity, Courses, Announcements, Assignments, Grading |

Dependencies go one way only. Where a module needs an answer from one built on top of it, it defines a small hook in `hooks.py` that the other fills in at startup:

- Courses asks "does this enrolment have work?" before changing a role, and which pages handle assignment and quiz items. Assignments and Quizzes answer.
- Courses shows links on the course page for modules above it. Grading adds "Grades", and Forums "Forum" while it is on.
- Courses leaves room for panels on the course page and the dashboard. Announcements fills both, Deadlines the dashboard, and Completion the course page.
- Courses leaves room next to each item, and for a note below each course on the dashboard. Completion fills both.
- Courses tells when a course is copied, in the same transaction. Assignments, Quizzes and Grading then copy their own part.
- Announcements and Grading tell when an announcement is posted and grades are released, in the same transaction. Notifications listens.
- Identity shows links on the list of users. Courses adds the page for adding many users, because it can also enrol them.
- Identity leaves room on the profile page, and its email command also empties the queues of other modules. Notifications uses both.
- Assignments asks "is this graded?" before accepting work, whether a new maximum grade is allowed, and for the grades to show on its pages. Grading answers.

## Layers within a module

1. **Interface:** handles requests and displays pages
2. **Application:** runs use cases, checks permissions and controls transactions
3. **Domain:** holds rules such as grade limits and late submission, testable without a database

Django models mix data and database code, so rules are kept in separate plain functions or classes, not in views or templates.

## Key decisions

| Decision | Reason |
|---|---|
| Permissions are checked in the application layer through one shared policy | Hiding a button is never the protection |
| Every page requires sign-in unless its view is marked public | A forgotten check fails closed |
| File contents are stored outside the database and the public web folder; every download passes a permission check | Submissions and hidden items must not be reachable by direct link |
| Files keep a random name on disk, and their type is decided from the extension and contents | Uploaded names and the browser's claims cannot be trusted |
| Copying a course duplicates its files | Replacing a file deletes the old one, which would break the other course |
| Grades are downloaded as an Excel file, not CSV | Excel reads CSV by the computer's regional settings, so with Turkish ones columns and decimals can go wrong; CSV cells can also turn into formulas |
| Lists of users are pasted, not uploaded | No files to open, and no trouble with separators and Turkish letters in CSV files |
| Server-rendered pages, no separate frontend or API | Avoids building and testing two applications |
| The use cases write the log themselves, in the same transaction | A database trigger would not know who made the change; the log pages are in Courses, because Audit knows no courses |
| Wrong passwords are counted in the database | The site runs as several processes, and no other shared storage is needed |
| Password reset requests, invitations for a list and notifications wait in the database for a command | Avoids installing a task queue; the command must run next to the site |
| Django's built-in admin is not installed; if added later, it is a developer tool only | It would bypass our permission checks and rules |

## Known limitations

Accepted for now:

- **Simultaneous edits:** quiz questions, announcements, course categories and people's own names are not checked, so there the last save wins.
- **Locking someone out:** anyone who knows an email address can keep its owner from signing in with wrong passwords. Choosing a new password helps until they start again.
- **Password reset requests:** their number is not limited, so someone can be sent many emails.
- **Upload size:** the 20 MB limit is checked after the whole file has arrived. When deploying, also set a request size limit in the web server.
- **Audit log:** someone with direct access to the database can change it, and it has no retention period, which a real institution would need for personal data.
- **Join codes:** repeated guesses are not limited. With about 10¹⁵ possible codes, guessing one is not realistic.
- **Links in copied courses:** links in texts that point to a page of the original course are not changed.
- **Virus scanning:** uploads are not scanned.

## Technology

| Need | Choice |
|---|---|
| Language and framework | Python 3.13, Django 5.2 (long-term support version) |
| Database | PostgreSQL 17 |
| Pages | Django templates |
| Small interactions | HTMX, only where needed |
| Styling | Bootstrap |
| Text pages | Markdown, rendered by markdown-it-py |
| Excel files | openpyxl |
| Tests | pytest; Playwright for the core flow in Chromium, Firefox and WebKit, axe for accessibility |
| Automatic tests | GitHub Actions, on Linux |
| Uploaded files | Private local folder |
| Running outside development | Gunicorn; WhiteNoise serves the styling |
| Load test | Locust |
| Local setup | PostgreSQL installed through Homebrew; Docker is not used |

Laravel, Spring Boot and ASP.NET Core were considered. Django was chosen for its built-in sign-in, password reset, forms, migrations and testing, and because its apps map well to the modules above. The university imposes no known technology constraints.
