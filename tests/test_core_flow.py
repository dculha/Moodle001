"""The core flow in a real browser, from creating a course to seeing the grade,
and a quiz from building it to seeing the score."""

import re
from datetime import timedelta

import pytest
from django.utils import timezone
from helpers import make_user
from playwright.sync_api import expect, sync_playwright

from courses import content
from courses.models import Category, Course, Enrolment
from courses.rules import STUDENT, TEACHER

PASSWORD = "a-long-passphrase"
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}


# Everything is created before the browser: Django refuses database access while
# Playwright is running.


@pytest.fixture
def users(live_server):
    return [
        make_user("Ada", password=PASSWORD, is_admin=True),
        make_user("Tess", password=PASSWORD),
        make_user("Sam", password=PASSWORD),
    ]


@pytest.fixture
def quiz_course(users):
    """A course with a section, for the teacher and the student."""
    _, teacher, student = users
    category = Category.objects.create(name="Science")
    course = Course.objects.create(
        category=category, code="CS101", title="Programming", is_visible=True
    )
    Enrolment.objects.create(user=teacher, course=course, role=TEACHER)
    Enrolment.objects.create(user=student, course=course, role=STUDENT)
    content.add_section(teacher, course.pk, title="Week 1", is_visible=True)


@pytest.fixture
def sign_in(live_server, users, browser_name):
    """Sign someone in, each with their own browser session."""
    with sync_playwright() as playwright:
        browser = getattr(playwright, browser_name).launch()

        def sign_in(name, viewport=None):
            page = browser.new_context(base_url=live_server.url, viewport=viewport).new_page()
            page.set_default_timeout(5_000)
            page.goto("/")
            page.get_by_role("link", name="Sign in").click()
            page.get_by_label("Email").fill(f"{name.lower()}@example.com")
            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("heading", name=f"Welcome, {name}")).to_be_visible()
            return page

        yield sign_in
        browser.close()


def fits_the_screen(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("screen", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_core_flow(sign_in, screen):
    admin = sign_in("Ada", viewport=screen)
    teacher = sign_in("Tess", viewport=screen)
    student = sign_in("Sam", viewport=screen)

    # The admin creates a category and a course, and enrols both users.
    admin.goto("/categories/")
    admin.get_by_label("Name").fill("Science")
    admin.get_by_role("button", name="Add").click()
    admin.goto("/courses/new/")
    admin.get_by_label("Category").select_option(label="Science")
    admin.get_by_label("Code").fill("CS101")
    admin.get_by_label("Title").fill("Programming")
    admin.get_by_role("button", name="Save").click()
    expect(admin.get_by_role("heading", name="Programming")).to_be_visible()
    for name, role in (("Tess", "Teacher"), ("Sam", "Student")):
        admin.get_by_role("link", name="Enrol users").click()
        admin.get_by_label("Search users by name or email").fill(name)
        admin.get_by_role("button", name="Search").click()
        admin.get_by_role("button", name=re.compile(f"{role} ?: {name}")).click()
        expect(admin.get_by_text("was enrolled as a")).to_be_visible()
        admin.get_by_role("link", name="Back to Programming").click()

    # The teacher opens the course, and adds a section and an assignment.
    teacher.goto("/dashboard/")
    teacher.get_by_role("link", name="Programming").click()
    teacher.get_by_role("link", name="Edit course").click()
    teacher.get_by_label("visible").check()
    teacher.get_by_role("button", name="Save").click()
    teacher.get_by_role("link", name="Add section").click()
    teacher.get_by_label("Title").fill("Week 1")
    teacher.locator("main form").get_by_role("button").click()
    teacher.get_by_role("link", name="Add assignment").click()
    teacher.get_by_label("Title").fill("Essay")
    due = timezone.localtime() + timedelta(days=1)
    teacher.get_by_label("Due date and time").fill(due.strftime("%Y-%m-%dT%H:%M"))
    teacher.get_by_label("Maximum grade").fill("20")
    teacher.locator("main form").get_by_role("button").click()
    expect(teacher.get_by_role("heading", name="Essay", exact=True)).to_be_visible()

    # The student hands in text and a file.
    student.goto("/dashboard/")
    student.get_by_role("link", name="Programming").click()
    student.get_by_role("link", name="Essay").click()
    student.get_by_role("link", name="Submit your work").click()
    student.get_by_label("Text").fill("My essay")
    student.get_by_label("File", exact=True).set_input_files(
        {"name": "essay.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.7 essay"}
    )
    assert fits_the_screen(student)
    student.get_by_role("button", name="Submit").click()
    expect(student.get_by_text("Your work was submitted.")).to_be_visible()

    # The teacher downloads and grades it.
    teacher.reload()
    teacher.get_by_role("link", name=re.compile("Grade ?: Sam")).click()
    expect(teacher.get_by_text("My essay")).to_be_visible()
    with teacher.expect_download() as download:
        teacher.get_by_role("link", name="Download essay.pdf").click()
    assert download.value.path().read_bytes() == b"%PDF-1.7 essay"
    teacher.get_by_label("Points").fill("17,5")
    teacher.get_by_label("Feedback").fill("Well argued")
    teacher.get_by_role("button", name="Save grade").click()

    # The student sees the grade only once it is released.
    student.reload()
    expect(student.get_by_text("Your work has been graded")).to_be_visible()
    expect(student.get_by_text("Well argued")).to_have_count(0)
    teacher.get_by_role("button", name="Release 1 grade").click()
    student.reload()
    expect(student.get_by_text("17.50 of 20")).to_be_visible()
    student.get_by_role("link", name="Back to Programming").click()
    student.get_by_role("link", name="Grades").click()
    expect(student.get_by_text("17.50 of 20 (87.5%)")).to_be_visible()
    expect(student.get_by_text("Well argued")).to_be_visible()
    assert fits_the_screen(student)

    teacher.get_by_role("link", name="Back to Programming").click()
    teacher.get_by_role("link", name="Grades").click()
    expect(teacher.get_by_text("17.50 of 20 (87.5%)")).to_be_visible()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("screen", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_quiz_flow(quiz_course, sign_in, screen):
    teacher = sign_in("Tess", viewport=screen)
    student = sign_in("Sam", viewport=screen)

    # The teacher builds a quiz and shows it.
    teacher.get_by_role("link", name="Programming").click()
    teacher.get_by_role("link", name="Add quiz").click()
    teacher.get_by_label("Title").fill("Capitals")
    due = timezone.localtime() + timedelta(days=1)
    teacher.get_by_label("Due date and time").fill(due.strftime("%Y-%m-%dT%H:%M"))
    teacher.get_by_role("button", name="Save").click()
    teacher.get_by_role("link", name="Add multiple choice question").click()
    teacher.get_by_label("Question").fill("Capital of Turkey?")
    teacher.get_by_label("Option 1", exact=True).fill("Oslo")
    teacher.get_by_label("Option 2", exact=True).fill("Ankara")
    teacher.get_by_label("Correct option").select_option(label="Option 2")
    teacher.get_by_role("button", name="Save").click()
    teacher.get_by_role("link", name="Add short answer question").click()
    teacher.get_by_label("Question").fill("Largest city of Turkey?")
    teacher.get_by_label("Accepted answers").fill("İstanbul")
    teacher.get_by_label("Points").fill("3")
    teacher.get_by_role("button", name="Save").click()
    teacher.get_by_role("link", name="Edit quiz").click()
    teacher.get_by_label("Visible to students").check()
    teacher.get_by_role("button", name="Save").click()

    # The student forgets a question, is warned, and sees the score.
    student.get_by_role("link", name="Programming").click()
    student.get_by_role("link", name="Capitals").click()
    student.get_by_role("link", name="Take the quiz").click()
    student.get_by_label("Ankara").check()
    student.get_by_role("button", name="Hand in").click()
    expect(student.get_by_role("alert")).to_contain_text("some questions have no answer")
    assert fits_the_screen(student)
    student.get_by_role("link", name="Question 2").click()
    student.get_by_role("textbox", name="Largest city of Turkey?").fill("istanbul")
    student.get_by_role("button", name="Hand in").click()
    expect(student.get_by_text("Score: 4 of 4")).to_be_visible()
    assert fits_the_screen(student)

    # Both see it in the grades.
    teacher.get_by_role("link", name="Back to Programming").click()
    student.get_by_role("link", name="Back to Capitals").click()
    student.get_by_role("link", name="Back to Programming").click()
    for page in (teacher, student):
        page.get_by_role("link", name="Grades").click()
        expect(page.get_by_text("4 of 4 (100.0%)")).to_be_visible()
