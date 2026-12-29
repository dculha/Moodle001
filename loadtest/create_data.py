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

from assignments.models import Assignment, Submission  # noqa: E402
from courses import content  # noqa: E402
from courses.models import Category, Course, CourseItem, Enrolment, ItemType  # noqa: E402
from courses.rules import STUDENT, TEACHER  # noqa: E402
from grading.models import Grade  # noqa: E402
from identity.models import User  # noqa: E402

DATABASE = "lms_load"
PASSWORD = "load-test-passphrase"
TEACHERS, STUDENTS, COURSES = 20, 479, 20  # with one admin, 500 users
LARGE_COURSE_STUDENTS, SMALL_COURSE_STUDENTS = 100, 60
ASSIGNMENTS = 15
GRADED, WAITING = 9, 3  # the other assignments are still open for work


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
                Grade.objects.bulk_create(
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
    with connection.cursor() as cursor:
        cursor.execute("analyze")  # as autovacuum does on a real site
    print(
        f"{User.objects.count()} users, {Course.objects.count()} courses, "
        f"{Submission.objects.count()} submissions, {Grade.objects.count()} grades"
    )


if __name__ == "__main__":
    main()
