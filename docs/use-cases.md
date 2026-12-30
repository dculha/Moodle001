# Core use cases

| ID | Use case | Actor | Acceptance criteria |
|---|---|---|---|
| UC-1 | Sign in | Any user | Valid credentials open the user's dashboard; invalid ones give an error that does not reveal whether the account exists; suspended users are refused; so is anyone after too many wrong passwords |
| UC-2 | Manage users | Admin | Can create, edit and suspend users; emails are unique; suspending keeps past submissions and grades; two admins editing the same user do not overwrite each other |
| UC-3 | Create a course | Admin | Course has a unique code, title and category; it starts hidden from students |
| UC-4 | Enrol users | Admin, teacher | Admin assigns teachers and students; a teacher can enrol students only in their own course; no duplicate enrolments |
| UC-5 | Build course content | Teacher | Can add, edit, reorder and hide sections and items; students never see hidden items, even by direct link |
| UC-6 | Create an assignment | Teacher | Has instructions, a due date, a maximum grade and a late-submission setting |
| UC-7 | Submit work | Student | Must be enrolled; accepts text or an allowed file; records the time; marks late work or refuses it, according to the setting |
| UC-8 | Grade work | Teacher | Can grade with or without a submission; grade is between 0 and the maximum; feedback is optional; the student sees neither until release |
| UC-9 | View grades | Student, teacher | Students see only their own released grades; teachers see everyone in their course |
| UC-10 | Build a quiz | Teacher | Has instructions, a due date and a number of attempts; can add, edit, reorder and delete questions, and preview the quiz; students never see a hidden quiz, nor the correct answers |
| UC-11 | Take a quiz | Student | Must be enrolled; the attempt limit and due date hold, also for simultaneous attempts; the score appears at once |
| UC-12 | View quiz results | Student, teacher | Students see only their own attempts; teachers see everyone's; scores appear in the gradebook and the course total |
| UC-13 | View the log | Admin, teacher | Every listed change appears with who, when, whom, before and after; refused changes do not; admins see everything, teachers their own courses, students nothing |
| UC-14 | Announce news | Teacher, student | Teachers and admins post, edit and delete; everyone who can open the course reads them there and, while recent, on the dashboard; nobody else learns of them |
| UC-15 | Join a course | Any user, teacher | Teachers and admins turn a code on, replace it and turn it off; whoever enters it becomes a student at once; codes that do not work reveal nothing |
| UC-16 | See deadlines | Student, teacher | Due dates of all the user's courses in one list, soonest first; students see what still needs work, and nothing that they cannot open |
| UC-17 | Weigh grades | Teacher, student | Teachers and admins divide assignments and quizzes into weighted categories; teachers and students see the same weighted total; students can check it but change nothing |
| UC-18 | Track progress | Student, teacher | Students mark content as done and undo it; assignments and quizzes follow the student's work; students see only their own progress, teachers everyone's in their course, without changing it |
| UC-19 | Discuss | Student, teacher | Everyone who can open the course starts discussions and replies while its forum is on; authors edit and delete their own posts; teachers and admins pin, lock and delete; nobody else learns of them |
| UC-20 | Get emails about news | Student, teacher | Released grades and new announcements are emailed, without points, feedback or text, to those who can open them at that moment; everyone can turn each kind off |
| UC-21 | Copy a course | Admin | The copy has the same content, quizzes and weights, with moved due dates; it starts hidden and holds nothing about people; changing one course never changes the other; if anything fails, nothing is copied, except that an archived course is copied without items whose file is missing |
| UC-22 | Download grades | Teacher, admin | The Excel file shows the same grades and totals as the gradebook, and marks what is not released; names and titles are never formulas; students cannot download it |
| UC-23 | Add many users | Admin | A pasted list is checked and shown before anything is saved; new people get an account and an invitation, and are enrolled if a course is chosen; existing accounts never change; with any mistake, nothing is saved |

UC-10 belongs to M7, UC-11 and UC-12 to M8.

## Agreed rules

1. **Roles:** admin is a system-wide role. Teacher and student are assigned per course, and a user has one role in each course.
2. **Resubmission:** a student can replace a submission until the due date, or until it is graded if late work is allowed. Once graded, it is locked.
3. **Unenrolment:** removes access but keeps submissions and grades.
4. **Course total:** released points divided by the maximum points of those released assignments. Quizzes count too (rule 40), and a course can have weights (rules 58 to 62).
5. **New users:** the admin enters a name and email; the user chooses their own password through an emailed link that works once and expires in 3 days. If an admin corrects the email before then, a new link is sent to the new address.
6. **Admin lockout:** admins cannot suspend themselves or remove their own admin role, so an active admin always remains.
7. **Email changes:** users edit their own name and password; only an admin can change an email address.
8. **Suspension:** ends the user's open sessions for good and blocks password links while it lasts. After reactivation the user must sign in again.
9. **Opening a course:** admins and the course's teachers always can; its students can only while it is visible. Anyone else gets "not found", so a link never reveals that a course exists.
10. **Editing a course:** teachers change the description and visibility; only admins change the code, title and category, or archive it.
11. **Archived courses:** read-only for everyone until an admin unarchives them. Students can still open them if they are visible.
12. **Finding users to enrol:** teachers enter a student's exact email address, so they cannot browse all users; admins search by name or email.
13. **Changing roles:** only an admin can change a role in a course, including enrolling a former teacher as a student. Not possible once the student has submitted work or been graded.
14. **Courses without a teacher:** allowed, because admins create courses before assigning anyone.
15. **Categories:** names are unique, and a category that contains courses cannot be deleted.
16. **Uploads:** up to 20 MB each: PDF, Word, PowerPoint, Excel, OpenDocument, TXT, CSV, PNG, JPG and ZIP. The contents must match the extension. HTML and SVG are refused because they can carry scripts.
17. **Opening files:** files are always downloaded, never displayed inside the site.
18. **Text pages:** written in Markdown. Raw HTML is shown as text, and images are off because they would load from other sites.
19. **Videos:** only YouTube and Vimeo are embedded. Videos elsewhere are added as links.
20. **Deleting content:** deleting an item is permanent, removes its file and asks for confirmation. Only an empty section can be deleted.
21. **New sections and items:** start visible, because the course itself starts hidden. Quizzes start hidden, so that they can be built first.
22. **What a student submits:** text, one file or both. When replacing work, the earlier file is kept unless the student chooses a new one or removes it.
23. **Due dates:** every assignment has one. All dates are shown and entered in one time zone, Europe/Istanbul by default.
24. **Late work:** judged by the current due date, so an extension clears late marks. Replacing on-time work after the due date makes it late, and the student is warned first. If the due date passes while the form is open, nothing is saved until the student has seen the warning and submits again.
25. **Deleting an assignment:** not possible once a student has submitted work or been graded. It can be hidden instead.
26. **Unenrolled students:** teachers still see and can grade their work, labelled "Unenrolled".
27. **Points:** up to two decimals, entered with a point or a comma.
28. **Releasing grades:** one button per assignment releases every grade given so far. Grades given later stay hidden until it is pressed again. Changes to a released grade show immediately.
29. **Before release:** a student who tries to replace graded work is told that it has been graded, but not the points or feedback.
30. **Removing a grade:** possible after a confirmation. The student can then hand in work again, if the due date and late setting allow it.
31. **Work replaced during grading:** if the student hands in work after the teacher opened the grading page, nothing is saved and the teacher is shown the new work.
32. **What counts in the total:** released grades of visible assignments, for students and teachers alike. Ungraded work does not count, so teachers enter 0 for missing work.
33. **Changing the maximum grade:** it cannot go below the highest points already given. Changing it changes the percentages.
34. **Quiz questions:** multiple choice (2 to 10 options, one correct), true/false, or short answer. Each is worth a whole number of points, and the quiz's maximum is their sum.
35. **Short answers:** the teacher lists the accepted answers. Capitals and extra spaces do not matter, and I, İ, ı and i count as the same letter.
36. **Attempts:** a quiz allows 1 to 10, and the best one counts. None are accepted after the due date.
37. **Handing in a quiz:** all questions are on one page and nothing is saved before that. The student is warned once about unanswered questions, which score 0.
38. **Quiz feedback:** students see their score at once. Which answers were right, and the correct ones, show only after the due date.
39. **Changing a quiz with attempts:** questions cannot be added, removed or given other points. Wording, order and correct answers can be changed, and every attempt is then scored again. A choice question keeps its number of options. The quiz can be hidden but not deleted.
40. **Quizzes in the total:** scores of visible quizzes count without being released. After the due date, a quiz that was not taken counts as 0, unless the course was archived while the quiz was still open or the student first joined after the due date. For enrolments from before M11 the time of joining is unknown, so it counts as 0.
41. **Quiz changed while open:** if the teacher changes what a student sees while they take the quiz, nothing is saved and the student is shown the new version with their answers kept. A change to only the correct answers is not mentioned, because that would give them away.
42. **Submitting twice:** sending the same quiz page twice, for example with a double click, uses one attempt.
43. **Reopening a quiz:** a teacher who moves a passed due date into the future is warned once if the quiz has attempts, because students could already see the correct answers.
44. **What is logged:** grades given, changed, released and removed; changes to the maximum of an assignment that has grades; changes to grade weights and to the grade category of an assignment or quiz; corrections to a quiz that students have taken, with the number of attempts scored again; enrolling, unenrolling and role changes; giving and removing the administrator role; suspending and reactivating accounts; deleting someone else's forum posts (rule 71). The first administrator, created on the command line, is not logged.
45. **Log entries:** saved together with the change or not at all. Saving without changing anything adds none. The site cannot edit or delete them, and they are kept forever.
46. **Names in the log:** people, courses and assignments keep the names they had at the time. For feedback, the log says only that it changed. Because users can change their own name, the log also shows each person's present email address, which only admins can change. Teachers see “Administrator” instead for an admin who is not in their course.
47. **Who sees the log:** admins see everything. Teachers see the log of their own courses, also when archived. Students see none.
48. **Announcements:** visible at once to everyone who can open the course, with the author's name and the time. They stay if the author leaves. Students cannot post or reply.
49. **Changing announcements:** any teacher of the course or admin can edit and delete them, after a confirmation. An edited one shows when it was edited, and keeps its author and place. Not possible in archived courses.
50. **Where announcements appear:** the latest 3 on the course page, and the latest 5 of the past 14 days on the dashboard, for the user's courses that are not archived. They are also emailed (rule 78).
51. **Join codes:** each course can have one, off by default. It is random, 10 characters long and without look-alikes such as O and 0. Capitals, spaces and dashes do not matter. Replacing it or turning it off stops the old one at once, and students who joined stay.
52. **Joining:** takes effect at once and always as a student. It works only while the course is visible and not archived. Every code that does not work gives the same message, so that it reveals nothing about the course. It is logged as an enrolment.
53. **After unenrolment:** a code no longer works for that user. A teacher or admin has to enrol them again, because removing a student would otherwise have no effect. With a working code, the user is told so. This shows that the code works, but they already know the course and still cannot join.
54. **Deadlines:** the due dates of assignments and quizzes in the user's courses that are not archived, grouped by day. Past ones have their own page. Students see only what they can open. Teachers see hidden items too, marked as such, and no status.
55. **What needs work:** an assignment until it is submitted or graded, and a quiz until its first attempt, even if attempts are left. "Graded" shows before release, but not the points.
56. **Overdue:** a missed assignment that accepts late work stays at the top until it is submitted or graded.
57. **Deadlines on the dashboard:** the next 5 within 14 days, for students only what needs work. Overdue work is only counted there, so that old work does not push out what comes next.
58. **Grade weights:** optional. A course can have up to 10 grade categories, with weights in whole percentages that add up to exactly 100. Without categories, the total stays unweighted. These are not the categories that courses belong to.
59. **Weighted total:** within a category, the points divided by the maximum. A category without results yet is left out, and the other weights count for more. The total is shown only as a percentage, because the points do not add up to it. Which grades and scores count stays the same (rules 32 and 40).
60. **Without a grade category:** in a course with weights, such an assignment or quiz does not count. The gradebook warns the teacher, and students see it too.
61. **Changing weights:** teachers of the course and admins can at any time, except in an archived course. It applies at once, also to released grades, and is logged. Removing a category leaves its items without one.
62. **Two teachers at once:** if someone else changed the weights or categories after the page was opened, nothing is saved and the page shows the present ones.
63. **Marking as done:** students mark pages, files, links and videos themselves, and can undo it. An assignment is done once the student has submitted work, and a quiz after the first attempt; nobody can mark these by hand. A grade without a submission does not make an assignment done, because teachers enter 0 for missing work.
64. **Progress:** the number of items done out of all items that students can see, on the course page and the dashboard. Hidden items do not count, but keep their marks for when they are shown again. Progress has no effect on grades.
65. **Who sees progress:** students see their own. Teachers of the course and admins see a table of all enrolled students, including what students marked themselves, and cannot change it. The course page tells students this.
66. **Progress after changes:** in an archived course it stays visible but cannot be changed. Unenrolled students are not in the table; their marks are kept and return if they are enrolled again. Marks are not logged. Deleting an item deletes its marks.
67. **Forum:** each course can have one, off by default. Teachers of the course and admins turn it on and off. While it is off, nobody can open its discussions; they are kept and return when it is turned on.
68. **Discussions:** everyone who can open the course can start one and reply. Replies are in one list, oldest first. Pinned discussions come first, then those with the latest post. The current teachers and admins are marked as such, because users can change their own name.
69. **Own posts:** only the author can edit a post, which then shows when it was edited. Authors can delete their replies, and a discussion that they started while it has no replies. A deleted reply loses its text and author's name, but its place shows that there was one.
70. **Moderation:** teachers of the course and admins can pin and lock discussions and delete any post or discussion, but not edit someone else's words. A locked discussion accepts no replies from anyone; posts in it can still be edited and deleted.
71. **Deleted by someone else:** logged with who did it, the author and the title of the discussion, never the text. Deleting a discussion adds one entry for each other author, with their number of posts.
72. **Forums over time:** read-only in archived courses. Posts stay, with the name, when their author leaves the course. Forum posts are not emailed.
73. **Sign-in attempts:** after 10 wrong passwords for one email address within 15 minutes, signing in with it is refused, also with the right password, until the oldest of them is 15 minutes ago. The message is the same whether or not the account exists. Signing in or choosing a new password through an emailed link starts the count again. This lets others keep someone from signing in for a while; without a limit, guessing could go on forever.
74. **Attempts from one network:** at most 100 wrong passwords within 15 minutes, for all accounts together. It is higher because a classroom can share one network address.
75. **Editing at the same time:** if a user, course, section, item, assignment, quiz or grade was changed after the page for editing it was opened, nothing is saved. The page keeps what was entered, shows the present values that differ, and saving again replaces them. Sending the same change twice is not refused. A chosen file has to be chosen again, because browsers forget it; saving without it is refused once.
76. **Password reset emails:** sent by a separate command, usually within seconds. The page takes equally long for every address, so its speed does not reveal who has an account. If sending fails, it is tried again for a day.
77. **Emails about grades:** each student whose grade is released gets one, with the course, the assignment and a link, but never the points or feedback, because email is not private. Changing a released grade sends nothing. A new grade after a removed one is emailed again once released.
78. **Emails about announcements:** sent once to everyone enrolled in the course, except the author, with the title and a link. The text is left out, because it can still be corrected. Edits are not emailed.
79. **Who gets no email:** whoever turned that kind off, was suspended or unenrolled, or cannot open the page. This is checked just before sending. Nothing is sent for archived courses, or after the announcement or grade was removed. What is posted or released while hidden from students is never emailed, also not when it becomes visible later.
80. **Turning emails off:** on the profile page, separately for grades and announcements. Both are on until the user changes them. Password emails cannot be turned off.
81. **Sending:** by the same command as password resets, which go first. Each recipient is separate, so when one email fails, only that one is tried again, and after those that were not tried yet. After a day it is dropped, also if the command was stopped all that time: old news is still on the site.
82. **Copying a course:** only admins, also from an archived course. The copy needs its own code, starts hidden and is not archived.
83. **What is copied:** sections, items, files, assignments, quizzes with their questions, and grade categories with their weights. Order and visibility stay the same.
84. **What is not copied:** enrolments, submissions, grades, attempts, progress, announcements, the forum and the join code. The forum starts off.
85. **Due dates in a copy:** all move by the same number of days, forward or back, and keep their time of day. If one would fall outside 2000 to 2099, nothing is copied.
86. **Missing files:** if a file is missing on disk, nothing is copied and the admin is told which item it belongs to. In an archived course nobody can replace it, so there the item is left out and named in a warning.
87. **Copies in the log:** the log of the copy shows who copied it and how the due dates moved. Only admins see from which course, because its teachers may not know that course.
88. **Downloading grades:** teachers of the course and admins, also in archived courses. The file holds the name, email address and status of each student in the gradebook, their points and their total, but no feedback. It is made for each download and not kept.
89. **Unreleased grades in the file:** included, shown as "not released", and listed on the second sheet. They do not count in the total, as in the gradebook.
90. **After the download:** the file is outside the control of the site, and the page says so. Downloads are not logged, because the log holds changes only.
91. **Pasting a list:** only admins. One person per line, with the name and then the email address, as copied from two columns of a spreadsheet, up to 500 lines. Empty lines are skipped.
92. **Checking a list:** the page first shows what would happen to each person. Mistakes are a missing name, an invalid or repeated address, an address with letters other than a to z (also refused when adding or editing one user, because such emails go elsewhere), a suspended user, and a teacher of the chosen course. If the list, the accounts or the course change after the check, the new result is shown and nothing is saved.
93. **People with an account:** are found by email address and keep their name and role. If a course is chosen, those who are not in it become students, including people who were unenrolled earlier. A former teacher becomes one only under rule 13.
94. **Invitations for a list:** wait in the database for the command that sends emails, after password resets and before notifications. The link is made when the email is sent, so its 3 days start then. Nothing is sent to someone who was suspended or chose a password in the meantime. Each is tried at least once, however long the command was stopped. A failed email is tried again for a day after the first attempt; after that the user can ask for a password reset.
