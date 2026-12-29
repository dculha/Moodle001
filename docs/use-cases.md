# Core use cases

| ID | Use case | Actor | Acceptance criteria |
|---|---|---|---|
| UC-1 | Sign in | Any user | Valid credentials open the user's dashboard; invalid ones give an error that does not reveal whether the account exists; suspended users are refused |
| UC-2 | Manage users | Admin | Can create, edit and suspend users; emails are unique; suspending keeps past submissions and grades |
| UC-3 | Create a course | Admin | Course has a unique code, title and category; it starts hidden from students |
| UC-4 | Enrol users | Admin, teacher | Admin assigns teachers and students; a teacher can enrol students only in their own course; no duplicate enrolments |
| UC-5 | Build course content | Teacher | Can add, edit, reorder and hide sections and items; students never see hidden items, even by direct link |
| UC-6 | Create an assignment | Teacher | Has instructions, a due date, a maximum grade and a late-submission setting |
| UC-7 | Submit work | Student | Must be enrolled; accepts text or an allowed file; records the time; marks late work or refuses it, according to the setting |
| UC-8 | Grade work | Teacher | Can grade with or without a submission; grade is between 0 and the maximum; feedback is optional; the student sees neither until release |
| UC-9 | View grades | Student, teacher | Students see only their own released grades; teachers see everyone in their course |

## Agreed rules

1. **Roles:** admin is a system-wide role. Teacher and student are assigned per course, and a user has one role in each course.
2. **Resubmission:** a student can replace a submission until the due date, or until it is graded if late work is allowed. Once graded, it is locked.
3. **Unenrolment:** removes access but keeps submissions and grades.
4. **Course total:** released points divided by the maximum points of those released assignments, with no weighting.
5. **New users:** the admin enters a name and email; the user chooses their own password through an emailed link that works once and expires in 3 days. If an admin corrects the email before then, a new link is sent to the new address.
6. **Admin lockout:** admins cannot suspend themselves or remove their own admin role, so an active admin always remains.
7. **Email changes:** users edit their own name and password; only an admin can change an email address.
8. **Suspension:** ends the user's open sessions for good and blocks password links while it lasts. After reactivation the user must sign in again.
