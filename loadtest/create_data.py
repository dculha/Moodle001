"""Fill the load test database with made-up people, courses, work and grades.

Run by run.py. Refuses any database other than the load test's own.
"""

import os
import random
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.hashers import make_password  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402

from announcements.models import Announcement  # noqa: E402
from assignments.models import Assignment, Submission  # noqa: E402
from audit import services as audit  # noqa: E402
from audit.models import Action, Entry  # noqa: E402
from completion.models import Tick  # noqa: E402
from courses import content  # noqa: E402
from courses.models import Category, Course, CourseItem, Enrolment, ItemType  # noqa: E402
from courses.rules import STUDENT, TEACHER  # noqa: E402
from forums.models import Discussion, Forum, Post  # noqa: E402
from grading.models import CategorisedItem, Grade, GradeCategory  # noqa: E402
from identity.models import User  # noqa: E402
from quizzes import services as quiz_services  # noqa: E402
from quizzes.models import Answer, Attempt, Quiz  # noqa: E402

DATABASE = "lms_load"
PASSWORD = "load-test-passphrase"
TEACHERS, STUDENTS, COURSES = 20, 479, 20  # with one admin, 500 users
LARGE_COURSE_STUDENTS, SMALL_COURSE_STUDENTS = 100, 60
ASSIGNMENTS = 15
GRADED, WAITING = 9, 3  # the other assignments are still open for work
QUIZZES, QUESTIONS = 3, 10  # the last quiz is still open
ANNOUNCEMENTS = 30
DISCUSSIONS, REPLIES = 30, 20


def main():
    if connection.settings_dict["NAME"] != DATABASE:
        sys.exit(f"Refusing to fill any database other than {DATABASE}.")
    random.seed(1)
    now = timezone.now()
    password = make_password(PASSWORD)  # checking it costs the same for everyone

    def add_users(name, count, **extra):
        return User.objects.bulk_create(
            User(email=f"{name}{i}@example.com", name=f"{name.title()} {i}", password=password, **extra)
            for i in range(count)
        )

    [admin] = add_users("admin", 1, is_admin=True)
    teachers = add_users("teacher", TEACHERS)
    students = add_users("student", STUDENTS)
    categories = Category.objects.bulk_create(Category(name=f"Category {i}") for i in range(4))

    for number in range(COURSES):
        course = Course.objects.create(
            category=categories[number % 4],
            code=f"C{number}",
            title=f"Course {number}",
            description="Made up for the load test.",
            is_visible=True,
        )
        Enrolment.objects.create(user=teachers[number], course=course, role=TEACHER)
        members = (
            students[:LARGE_COURSE_STUDENTS]
            if number == 0
            else random.sample(students, SMALL_COURSE_STUDENTS)
        )
        enrolments = Enrolment.objects.bulk_create(
            Enrolment(user=user, course=course, role=STUDENT) for user in members
        )
        sections = [
            content.add_section(admin, course.pk, title=f"Week {week}", is_visible=True)
            for week in range(1, 6)
        ]
        for section in sections:
            content.add_item(
                admin,
                course.pk,
                section.pk,
                type=ItemType.PAGE,
                title="Reading",
                is_visible=True,
                content="# Reading\n\n" + "Some **text** to read.\n\n" * 40,
            )
            content.add_item(
                admin,
                course.pk,
                section.pk,
                type=ItemType.FILE,
                title="Slides",
                is_visible=True,
                content=SimpleUploadedFile("slides.pdf", b"%PDF-1.7 " + os.urandom(1_000_000)),
            )
        readings = CourseItem.objects.filter(
            section__course=course, type__in=[ItemType.PAGE, ItemType.FILE]
        )
        Tick.objects.bulk_create(
            Tick(enrolment=enrolment, item=item)
            for item in readings
            for enrolment in enrolments
            if random.random() < 0.5
        )
        for index in range(ASSIGNMENTS):
            is_open = index >= GRADED + WAITING
            item = CourseItem.objects.create(
                section=sections[index % 5],
                type=ItemType.ASSIGNMENT,
                title=f"Assignment {index + 1}",
                position=2 + index // 5,
            )
            assignment = Assignment.objects.create(
                item=item,
                instructions="Write about the **reading**.",
                due_at=now + timedelta(days=7 if is_open else -7),
                max_points=20,
            )
            if is_open:
                continue
            submitted = [enrolment for enrolment in enrolments if random.random() < 0.9]
            Submission.objects.bulk_create(
                Submission(
                    assignment=assignment,
                    enrolment=enrolment,
                    text="My work. " * 200,
                    submitted_at=now - timedelta(days=8),
                )
                for enrolment in submitted
            )
            if index < GRADED:
                grades = Grade.objects.bulk_create(
                    Grade(
                        assignment=assignment,
                        enrolment=enrolment,
                        points=Decimal(random.randint(0, 40)) / 2,
                        feedback="Well argued. " * 10,
                        grader=teachers[number],
                        graded_at=now,
                        released_at=now,
                    )
                    for enrolment in submitted
                )
                Entry.objects.bulk_create(
                    audit.build(
                        teachers[number],
                        action,
                        subject=grade.enrolment.user,
                        course=course,
                        item=item.title,
                        new=f"{grade.points:.2f} of 20",
                    )
                    for action in (Action.GRADE_GIVEN, Action.GRADE_RELEASED)
                    for grade in grades
                )
        Announcement.objects.bulk_create(
            Announcement(
                course=course,
                author=teachers[number],
                title=f"News {index}",
                text="Some **news** to read.\n\n" * 5,
                created_at=now - timedelta(days=index),
            )
            for index in range(ANNOUNCEMENTS)
        )
        Forum.objects.create(course=course)
        discussions = Discussion.objects.bulk_create(
            Discussion(course=course, title=f"Discussion {index}") for index in range(DISCUSSIONS)
        )
        Post.objects.bulk_create(
            Post(
                discussion=discussion,
                author=members[index % len(members)],
                text="Some **thoughts** to read.\n\n" * 3,
                created_at=now - timedelta(hours=REPLIES - index),
                is_opening=index == 0,
            )
            for discussion in discussions
            for index in range(REPLIES + 1)
        )
        for index in range(QUIZZES):
            add_quiz(admin, course, sections[index], enrolments, now, is_open=index == QUIZZES - 1)
        weights = {ItemType.ASSIGNMENT: ("Homework", 60), ItemType.QUIZ: ("Quizzes", 40)}
        for type, (name, weight) in weights.items():
            category = GradeCategory.objects.create(course=course, name=name, weight=weight)
            CategorisedItem.objects.bulk_create(
                CategorisedItem(item=item, category=category)
                for item in CourseItem.objects.filter(section__course=course, type=type)
            )
    with connection.cursor() as cursor:
        cursor.execute("analyze")  # as autovacuum does on a real site
    print(
        f"{User.objects.count()} users, {Course.objects.count()} courses, "
        f"{Submission.objects.count()} submissions, {Grade.objects.count()} grades, "
        f"{Attempt.objects.count()} quiz attempts, {Entry.objects.count()} log entries, "
        f"{Tick.objects.count()} items marked as done, "
        f"{Post.objects.count()} forum posts"
    )


def add_quiz(admin, course, section, enrolments, now, *, is_open):
    quiz = quiz_services.add_quiz(
        admin,
        course.pk,
        section_id=section.pk,
        title="Open quiz" if is_open else "Past quiz",
        is_visible=True,
        instructions="Answer all questions.",
        due_at=now + timedelta(days=7),
        max_attempts=10,
    )
    for number in range(QUESTIONS):
        is_short = number % 2
        quiz_services.add_question(
            admin,
            course.pk,
            quiz.item_id,
            type="short" if is_short else "choice",
            text=f"Question about the **reading**, number {number + 1}?",
            points=2,
            options=[("Yes", True)] if is_short else [(c, c == "B") for c in "ABCD"],
        )
    questions = list(quiz.questions.prefetch_related("options"))
    # Two earlier attempts each. All have the same answers, which are worth 10 points.
    attempts = Attempt.objects.bulk_create(
        Attempt(quiz=quiz, enrolment=enrolment, submitted_at=now, points=10)
        for enrolment in enrolments
        for _ in range(2)
    )
    Answer.objects.bulk_create(
        Answer(attempt=attempt, question=question, text="Yes")
        if question.type == "short"
        else Answer(attempt=attempt, question=question, option=question.options.all()[0])
        for attempt in attempts
        for question in questions
    )
    if not is_open:
        Quiz.objects.filter(pk=quiz.pk).update(due_at=now - timedelta(days=7))


if __name__ == "__main__":
    main()
