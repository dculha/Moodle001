# Quality report

Measured on 29 December 2026, at the end of M6. Performance was measured again on 30 December 2026, at the end of M19, with quizzes, the log, announcements, deadlines, grade weights, progress, forums, notifications and Excel files.

| ID | Target | Result |
|---|---|---|
| NFR-1 | 95% of requests within 1 second with 50 simultaneous users | **Met:** 95% within 0.1 seconds |
| NFR-4 | A confirmed submission survives an application restart | **Met**, also after a forced stop |
| NFR-5 | One documented, successfully tested backup and restore | **Met** |
| NFR-6 | Passwords hashed and guessing them limited; tests show each role is denied what it should not do | **Met**, in the tests of each milestone |
| NFR-8 | Core pages meet WCAG 2.2 AA | **No known problems.** Not proven: the screen reader check below is still to do |
| NFR-9 | Core flow works on phone and desktop | **Met** in Chromium, Firefox and WebKit at both sizes; not tried on a real phone |
| NFR-11 | Grading and permission rules covered by automated tests | **Met** |

## Performance (NFR-1)

`loadtest/run.py` starts the site with Gunicorn, without debug mode, and lets Locust act as 50 people for one minute: 44 students, 5 teachers and an admin. All sign in during the first 5 seconds, then wait 1 to 5 seconds between clicks. The database holds 500 users, 20 courses, 13,421 submissions, 10,040 grades, 7,440 quiz attempts, 20,080 log entries, 6,152 items marked as done, 600 announcements and 12,600 forum posts. Every student and teacher works in the same course, which has 100 students, 15 assignments and 3 quizzes of 10 questions. Each course has two grade categories.

| Page | Requests | Average | 95% within |
|---|---|---|---|
| Signing in | 50 | 181 ms | 200 ms |
| Gradebook with 100 students | 17 | 89 ms | 109 ms |
| Saving a grade | 18 | 79 ms | 99 ms |
| Submitting a 0.5 MB file | 36 | 78 ms | 110 ms |
| Gradebook of 100 students as an Excel file | 5 | 69 ms | 73 ms |
| Posting a reply in the forum | 18 | 64 ms | 97 ms |
| Log of all changes | 5 | 63 ms | 86 ms |
| Handing in a quiz | 43 | 62 ms | 79 ms |
| Marking an item as done | 47 | 62 ms | 85 ms |
| Progress of 100 students | 2 | 52 ms | 58 ms |
| Assignment page (student) | 85 | 51 ms | 69 ms |
| Course page | 339 | 45 ms | 61 ms |
| Dashboard | 49 | 41 ms | 61 ms |
| Posting an announcement to 100 students | 2 | 37 ms | 41 ms |
| Discussion | 37 | 37 ms | 48 ms |
| Own grades | 55 | 32 ms | 42 ms |
| Deadlines | 59 | 32 ms | 45 ms |
| Forum | 39 | 28 ms | 38 ms |
| **All requests** | **1,260** | **47 ms** | **97 ms** |

No request failed, and the slowest took 210 ms. Showing progress, added in M14, made the course page slower (30 ms on average in M13) and the dashboard slightly (34 ms). Forums changed neither, and limiting sign-in attempts did not make signing in slower. Queueing 100 emails takes little time (posting an announcement took 47 ms in M16 without it and 55 ms in M17 with it). The emails themselves were not sent during the test. No page needed to be made faster.

An earlier run in M8 was just as fast, but 2 of its 1,310 requests were lost. Gunicorn closed idle connections after 2 seconds, and a click at that moment got no answer. With clicks timed at that moment, 36 of 1,502 were lost, and none after the time was set to 75 seconds in `gunicorn.conf.py`.

**Limits:** the site, the database and the simulated users shared one Mac mini with 10 processor cores and 24 GB of memory. There was no network delay and no HTTPS. A smaller server would be slower. Pages with few requests, such as the gradebook, are less precisely measured.

## Reliability (NFR-4)

`tests/test_recovery.py` hands in text and a file, force-stops the server as soon as the submission is confirmed, starts it again and reads both back.

**Limits:** this covers a crash of the site, not a power failure or a broken disk. Backups are for those.

## Backup and restore (NFR-5)

The instructions are in the [README](../README.md#back-up-and-restore). The automated tests restore into a new database and folder and compare every row of every table, every ID counter and every file. They also check that a damaged or incomplete backup is refused, that nothing is overwritten and that a failed restore leaves nothing behind.

A rehearsal with the load test's data (96 MB, 100 files) took 0.3 seconds to back up and 0.5 seconds to restore. All files and the five main tables were identical, and signing in, viewing grades and downloading a file worked on the restored site.

**Limits:** backups are made by hand, and anything saved after the last one is lost when it is needed. The backup refuses to run while others use the database, but cannot notice a running site that is idle, so stop the site yourself.

## Accessibility (NFR-8) and phones (NFR-9)

`tests/test_accessibility.py` opens the core pages as a visitor, student, teacher and admin in Chromium, Firefox and WebKit, the engine of Safari, and checks that:

- axe finds no violations of WCAG 2.0, 2.1 and 2.2, levels A and AA
- pages never scroll sideways at 320 pixels wide, which equals 400% zoom; wide tables scroll inside their own area
- every link, button and field is reached with Tab, in order, with visible focus, starting with "Skip to content"
- each page has one main heading and a title that tells it apart
- a mistake in a form is tied to its field

`tests/test_core_flow.py` runs the whole core flow, and building and taking a quiz, at desktop and at phone size.

Found and fixed in M6:

- links in the top bar and in section headers were too pale against grey
- pages with tables scrolled sideways on narrow screens
- the page for an expired password link had the title "Choose a password"

Checked by eye: the two fields that axe could not judge (dark text on white), the focus mark on the date field's calendar button, and four teacher pages at 320 pixels.

Firefox and WebKit were added in M20. They showed no faults in the pages. Safari reaches links and buttons with Option+Tab, or with Tab after turning that on in its settings, so the keyboard test uses Option+Tab there.

One thing is open: in WebKit, when Tab goes from the last element of a long page straight to the first, the first two links have the focus but stay out of view. Moving forwards and backwards within the page works. In Safari itself, Tab may go to the toolbar in between, so step 17 below checks it.

**Limits:** automatic checks find only part of all problems. Playwright's WebKit is close to Safari but not the same. Safari itself, real phones and screen readers were not tried. Embedded YouTube and Vimeo players are outside our control.

### Still to do: a screen reader check

About 25 minutes with VoiceOver in Safari on a Mac. Turn it on and off with Command+F5. Control+Option (VO) with the arrow keys moves through the page.

1. **Sign in** with a wrong password. Is the error read out, or easy to find?
2. **Open a course.** Press VO+U and look at the headings and links. Does each link make sense by itself, such as "Edit, Week 1"?
3. **Submit work** as a student without entering anything, then with text. Are the field names, the error and the confirmation clear?
4. **Grade that work** as a teacher and enter too many points. Is the error read together with the Points field?
5. **Open the gradebook** and move through the table with VO and the arrow keys. Are the student and the assignment read with each grade?

6. **Take a quiz** as a student and leave a question open. Is each question read with its options, and is the warning read out?
7. **Open the deadlines** from the dashboard. Is each title read with its status, course and time?
8. **Open an announcement** from the dashboard. Are the title, author and date clear?
9. **Join a course** with a wrong code. Is the error read together with the Code field?
10. **Open your grades** in a course with weights. Is the weights table read with its headings, and each result with its category?
11. **Mark an item as done** on the course page. Does the button name the item, and is it clear afterwards that it is done?
12. **Read a discussion** in the forum and reply. Is it clear who wrote each post, and which post each button belongs to?
13. **Edit a section** in two tabs and save both. Are the message and the present values read out in the second?
14. **Turn off an email** on your profile. Are the two checkboxes read with their labels, and is it clear that it was saved?
15. **Copy a course** as an admin and leave the days empty. Is the error read together with its field, and the help text too?
16. **Download the grades** as a teacher and open the file. Does the link say what it does, and are unreleased grades read as such?
17. **Without VoiceOver**, open a long discussion in Safari and press Option+Tab past the last button until the focus is at the top again. Is "Skip to content" visible?
18. **Paste a list of users** as an admin, with one invalid address. Is it read out that there are mistakes, and is each one read with its line?

Note the date and any problems here.
