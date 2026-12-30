# Requirements

## Context

A Learning Management System with functionality similar to Moodle, built from scratch as a university project by one developer. It is developed incrementally, in milestones that each end in something demonstrable. There is currently no deadline.

**Core flow:** an admin creates a course, a teacher adds content and an assignment, a student submits, the teacher grades, and the student sees the grade.

## Assumptions

- One institution; no multi-tenancy
- Designed for about 500 users, tested with 50 simultaneous users
- Demo data only; no real student records

## Roles

- **Administrator:** system-wide role; manages users, categories and courses
- **Teacher:** assigned per course; builds content, enrols students, grades
- **Student:** assigned per course; views content, submits work, views own grades

A user can be a teacher in one course and a student in another.

## Functional requirements

### Must have (committed scope)

| ID | Area | Requirement |
|---|---|---|
| FR-1 | Accounts | Sign in and out, reset password, edit profile |
| FR-2 | Accounts | Admin creates, edits and suspends users |
| FR-4 | Permissions | Teacher and student roles assigned per course |
| FR-6 | Courses | Create, edit, hide and archive courses; organize by category |
| FR-7 | Courses | Divide courses into ordered sections |
| FR-9 | Enrolment | Manual enrolment by an admin or teacher |
| FR-11 | Content | Text pages, files, links and embedded video |
| FR-13 | Assignments | Text or file submission, due dates, late rules |
| FR-14 | Assignments | Teacher grading with written feedback |
| FR-18 | Gradebook | Student sees own grades; teacher sees the whole course |

### Added after the core flow

| ID | Area | Requirement |
|---|---|---|
| FR-16 | Quizzes | Multiple choice, true/false and short answer, auto-graded |
| FR-30 | Accounts | Admin adds many users at once and enrols them as students |
| FR-10 | Enrolment | Self-enrolment with a join code |
| FR-19 | Gradebook | Weighted grade categories |
| FR-29 | Gradebook | Download the gradebook as an Excel file |
| FR-20 | Communication | Course announcements |
| FR-21 | Communication | One discussion forum per course |
| FR-27 | Communication | Emails about released grades and announcements, which users can turn off |
| FR-23 | Progress | List of deadlines, and activity completion |
| FR-28 | Courses | Copy a course without its people and their work |
| FR-26 | Administration | Audit log of grade, role and enrolment changes |

### Out of scope

Third-party plugins, SCORM/H5P/LTI, single sign-on, changing users in bulk, private messaging, nested forum replies, forum attachments, anonymous posts, unread markers, graded posts, custom roles, copying single sections or items, exporting a course, rubrics, group submission, question bank, quiz time limits, saved quiz drafts, partial credit, essay questions, manual changes to quiz scores, importing grades, conditional access, certificates, badges and activity reports.

## Milestones

| Milestone | Result |
|---|---|
| M0 | Project foundation |
| M1 | Accounts: sign-in, password reset, profile, user management |
| M2 | Categories, courses and enrolment |
| M3 | Sections, content and file uploads |
| M4 | Assignments and submissions |
| M5 | Grading and gradebook, completing the core flow |
| M6 | Performance, accessibility, and backup and restore checks |
| M7 | Quizzes: building and previewing them |
| M8 | Quizzes: taking them, automatic scores, and quizzes in the gradebook |
| M9 | Audit log |
| M10 | Course announcements |
| M11 | Self-enrolment with a join code |
| M12 | Deadlines of all courses in one list |
| M13 | Weighted grade categories |
| M14 | Activity completion |
| M15 | Course forums |
| M16 | Hardening: limited sign-in attempts, no overwritten edits, queued password reset emails |
| M17 | Email notifications for released grades and announcements |
| M18 | Copying a course |
| M19 | Gradebook as an Excel file |
| M20 | Browser tests in Firefox and WebKit |
| M21 | Adding many users at once |
| M22 | Tests that run on GitHub after each push |


## Non-functional requirements

| ID | Quality | Testable target |
|---|---|---|
| NFR-1 | Performance | 95% of requests finish within 1 second with 50 simultaneous users |
| NFR-4 | Reliability | A confirmed submission survives an application restart |
| NFR-5 | Recovery | One documented, successfully tested backup and restore |
| NFR-6 | Security | Passwords hashed and guessing them limited; automated tests show each role is denied actions it should not perform |
| NFR-8 | Accessibility | Core pages meet WCAG 2.2 AA |
| NFR-9 | Usability | Core flow works on phone and desktop |
| NFR-11 | Maintainability | Grading and permission rules covered by automated tests |

IDs are kept from the first draft, so gaps in the numbering are intentional.
