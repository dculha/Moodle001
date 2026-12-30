# Domain model

## Entities

| Entity | Key information | Notes |
|---|---|---|
| **User** | name, email, password hash, status, is-admin | Suspended, never deleted, once they have course history |
| **Category** | name | Flat list, no nesting |
| **Course** | code, title, description, visibility, archived and when, join code | Belongs to one category; the code is unique, ignoring case |
| **Enrolment** | user, course, role, status, first joined | Role is teacher or student; unenrolling makes it inactive |
| **Section** | title, position, visibility | Belongs to one course |
| **CourseItem** | title, position, visibility, type | Belongs to one section; type is page, file, link, video, assignment or quiz |
| **Assignment** | instructions, due date, maximum grade, late setting | The details of an assignment-type CourseItem |
| **Submission** | text, file, submitted time | At most one per enrolment per assignment; late is worked out from the current due date, not stored |
| **Grade** | points, feedback, grader, graded time, released time | At most one per enrolment per assignment; does not require a submission |
| **Grade category** | name, weight | Belongs to one course, which has none or up to 10; not the category of the course itself |
| **Quiz** | instructions, due date, number of attempts | The details of a quiz-type CourseItem; the maximum is the sum of its questions' points, not stored |
| **Question** | type, text, points, position | Belongs to one quiz; type is multiple choice, true/false or short answer |
| **Option** | text, is-correct, position | A choice of a question, or for short answers an accepted answer |
| **Attempt** | submitted time, points | One handed-in quiz of one enrolment; the points are worked out from the answers, and again when a question is corrected |
| **Answer** | chosen option or text | At most one per question per attempt; unanswered questions have none |
| **Announcement** | title, text, author, posted time, edited time | Belongs to one course |
| **Forum** | on or off | At most one per course; without one it is off |
| **Discussion** | title, pinned, locked | Belongs to one course |
| **Post** | text, author, posted time, edited time, is-opening, is-deleted | Belongs to one discussion; the first is its opening post, the others are replies |
| **Log entry** | time, action, who did it, whom it concerns, course, assignment or quiz, before, after, details | Never changed or deleted; names are copied as they were |
| **Tick** | None besides its relationships | A page, file, link or video that a student marked as done; at most one per enrolment per item |
| **Sign-in failure** | hashed email or network address, time | Deleted after 15 minutes |
| **Password reset request** | email, site, time | Deleted once sent; holds no link, and may be for an address without an account |
| **Invitation** | site, time | An email that waits to be sent to a new user from a pasted list; holds no link, deleted once sent |
| **Notification settings** | grades on, announcements on | At most one per user; without them both are on |
| **Notification** | time | An email that waits to be sent to one enrolment, about one announcement or one grade; deleted with it or once sent |
| **StoredFile** | original name, size, type, storage location | Used by file items and submissions |

## Relationships

- Category 1 to many Course
- Course 1 to many Section, Section 1 to many CourseItem
- CourseItem 1 to 0..1 Assignment, CourseItem 1 to 0..1 Quiz
- Quiz 1 to many Question, Question 1 to many Option
- Enrolment 1 to many Attempt, Quiz 1 to many Attempt, Attempt 1 to many Answer
- User 1 to many Enrolment, Course 1 to many Enrolment
- Course 1 to many Announcement
- Course 1 to 0..1 Forum, Course 1 to many Discussion, Discussion 1 to many Post
- Course 1 to many Grade category, Grade category 1 to many CourseItem (assignments and quizzes; optional)
- Enrolment 1 to many Tick, CourseItem 1 to many Tick
- Enrolment 1 to many Submission, Assignment 1 to many Submission
- Enrolment 1 to many Grade, Assignment 1 to many Grade

## Invariants

1. A user has only one enrolment per course; re-enrolling reactivates it.
2. Submissions, attempts and grades must belong to a student enrolment in the course of the assignment or quiz.
3. An item is visible to students only if its course, section and the item itself are all visible.
4. Points are between 0 and the assignment's maximum.
5. Once a grade exists, the student cannot submit or replace work for that assignment.
6. Course totals are calculated from the released grades of visible assignments and the best attempts of visible quizzes, with the course's weights if it has any, and not stored.
7. A file item has exactly one stored file; other items have none.
8. A submission has text, a file or both.
9. Multiple choice and true/false questions have exactly one correct option. All options of a short answer question are correct.
10. An enrolment never has more attempts than the quiz allowed at the time.
11. Once a quiz has attempts, its questions, their points and the number of choices are fixed.
12. The weights of a course's grade categories add up to 100, and their names are unique, ignoring case.
13. An item's grade category belongs to the course of the item.
14. Only students of the item's course can tick an item, and never an assignment or quiz.
15. A discussion has exactly one opening post, which is only deleted together with the discussion. A deleted reply has no text.

## Decisions

| Decision | Reason | Trade-off |
|---|---|---|
| Submission belongs to Enrolment, not directly to User | Ties work to course membership and preserves it after unenrolment | One extra step to reach the user |
| Replacing a submission overwrites it | Simpler model | Earlier drafts are lost |
| Grade belongs to Enrolment and Assignment, not to Submission | Teachers can give a zero for missing work or grade offline work | Grade and submission must be matched when displayed |
| Accepted short answers are stored as options | One table and one way to edit all question types | The name fits short answers less well |
| Quiz scores are not stored as grades | They need no grader, feedback or release | The gradebook combines two kinds of results |
| Only ticks are stored; whether an assignment or quiz is done is worked out from the work | The two can never disagree | Progress is counted again for each page |
| The points of an attempt are stored | The gradebook stays fast | They must be worked out again when a question is corrected |
