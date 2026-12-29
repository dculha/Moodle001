# Domain model

## Entities

| Entity | Key information | Notes |
|---|---|---|
| **User** | name, email, password hash, status, is-admin | Suspended, never deleted, once they have course history |
| **Category** | name | Flat list, no nesting |
| **Course** | code, title, description, visibility, archived | Belongs to one category; the code is unique, ignoring case |
| **Enrolment** | user, course, role, status | Role is teacher or student; unenrolling makes it inactive |
| **Section** | title, position, visibility | Belongs to one course |
| **CourseItem** | title, position, visibility, type | Belongs to one section; type is page, file, link, video, assignment or quiz |
| **Assignment** | instructions, due date, maximum grade, late setting | The details of an assignment-type CourseItem |
| **Submission** | text, file, submitted time | At most one per enrolment per assignment; late is worked out from the current due date, not stored |
| **Grade** | points, feedback, grader, graded time, released time | At most one per enrolment per assignment; does not require a submission |
| **Quiz** | instructions, due date, number of attempts | The details of a quiz-type CourseItem; the maximum is the sum of its questions' points, not stored |
| **Question** | type, text, points, position | Belongs to one quiz; type is multiple choice, true/false or short answer |
| **Option** | text, is-correct, position | A choice of a question, or for short answers an accepted answer |
| **StoredFile** | original name, size, type, storage location | Used by file items and submissions |

## Relationships

- Category 1 to many Course
- Course 1 to many Section, Section 1 to many CourseItem
- CourseItem 1 to 0..1 Assignment, CourseItem 1 to 0..1 Quiz
- Quiz 1 to many Question, Question 1 to many Option
- User 1 to many Enrolment, Course 1 to many Enrolment
- Enrolment 1 to many Submission, Assignment 1 to many Submission
- Enrolment 1 to many Grade, Assignment 1 to many Grade

## Invariants

1. A user has only one enrolment per course; re-enrolling reactivates it.
2. Submissions and grades must belong to a student enrolment in the assignment's course.
3. An item is visible to students only if its course, section and the item itself are all visible.
4. Points are between 0 and the assignment's maximum.
5. Once a grade exists, the student cannot submit or replace work for that assignment.
6. Course totals are calculated from the released grades of visible assignments, not stored.
7. A file item has exactly one stored file; other items have none.
8. A submission has text, a file or both.
9. Multiple choice and true/false questions have exactly one correct option. All options of a short answer question are correct.

## Decisions

| Decision | Reason | Trade-off |
|---|---|---|
| Submission belongs to Enrolment, not directly to User | Ties work to course membership and preserves it after unenrolment | One extra step to reach the user |
| Replacing a submission overwrites it | Simpler model | Earlier drafts are lost |
| Grade belongs to Enrolment and Assignment, not to Submission | Teachers can give a zero for missing work or grade offline work | Grade and submission must be matched when displayed |
| Accepted short answers are stored as options | One table and one way to edit all question types | The name fits short answers less well |

The attempts of students are added in M8.
