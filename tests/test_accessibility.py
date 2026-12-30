"""NFR-8 and NFR-9: automatic checks of the core pages in a real browser.

These find only some problems. docs/quality-report.md lists the manual checks.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from axe_playwright_python.sync_playwright import Axe
from django.contrib.auth.tokens import default_token_generator
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from helpers import make_user, url
from playwright.sync_api import sync_playwright

from announcements import services as announcement_services
from assignments import services as assignment_services
from completion import services as completion_services
from courses import content
from courses import services as course_services
from courses.models import Category, Course, Enrolment
from courses.rules import STUDENT, TEACHER
from forums import services as forum_services
from grading import services as grading_services
from quizzes import services as quiz_services
from quizzes.models import Quiz

pytestmark = pytest.mark.django_db(transaction=True)

WCAG = {
    "runOnly": {
        "type": "tag",
        "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"],
    }
}
DESKTOP = {"width": 1280, "height": 800}
# The width at which WCAG requires pages to work without scrolling sideways. It
# also equals a normal window at 400% zoom.
NARROW = {"width": 320, "height": 640}


def add_questions(teacher, course_id, item_id):
    return [
        quiz_services.add_question(
            teacher, course_id, item_id, type=type, text=f"A {type} question", points=2,
            options=options,
        ).pk
        for type, options in {
            "choice": [("One", True), ("a-long-option-that-does-not-fit-on-a-narrow-screen", False)],
            "true-false": [("True", True), ("False", False)],
            "short": [("Yes", True)],
        }.items()
    ]


def hand_in(student, course_id, item_id):
    """One right answer, one wrong and one missing."""
    form = quiz_services.get_quiz_form(student, course_id, item_id)
    choice, _, short = form.questions
    return quiz_services.hand_in(
        student,
        course_id,
        item_id,
        answers={choice.pk: str(choice.options[0][0]), short.pk: "No"},
        seen_version=form.version,
        seen_used=form.used,
        blank_warned=True,
    ).pk


@pytest.fixture
def people():
    """A course with every type of content, work and grade, and its people."""
    admin = make_user("Ada", is_admin=True)
    teacher, student, late = make_user("Tess"), make_user("Sam"), make_user("Nora")
    category = Category.objects.create(name="Science")
    course = Course.objects.create(
        category=category,
        code="CS101",
        title="Introduction to programming",
        description="First steps.",
        is_visible=True,
    )
    Enrolment.objects.create(user=teacher, course=course, role=TEACHER)
    sam = Enrolment.objects.create(user=student, course=course, role=STUDENT)
    Enrolment.objects.create(user=late, course=course, role=STUDENT)
    section = content.add_section(teacher, course.pk, title="Week 1", is_visible=True)
    items = {
        type: content.add_item(
            teacher,
            course.pk,
            section.pk,
            type=type,
            title=f"A {type}",
            is_visible=type != "link",
            content=value,
        ).pk
        for type, value in {
            "page": "# Heading\n\nSome **text**\n\n- one\n- two\n\n[A link](https://example.com)",
            "link": "https://example.com/a-long-address-that-does-not-fit-on-a-narrow-screen",
            "file": SimpleUploadedFile("notes.pdf", b"%PDF-1.7 notes"),
        }.items()
    }
    assignments = [
        assignment_services.add_assignment(
            teacher,
            course.pk,
            section_id=section.pk,
            title=title,
            is_visible=True,
            instructions="Write **clearly**",
            due_at=timezone.now() + timedelta(days=days),
            max_points=20,
            accepts_late=True,
        ).item_id
        for title, days in (("Essay", 1), ("Lab report", -1), ("Project", 1), ("Exam", 1))
    ]
    graded, late_work, waiting, _ = assignments
    for item_id in assignments[:3]:
        file = SimpleUploadedFile("a-rather-long-file-name.pdf", b"%PDF-1.7 work")
        assignment_services.submit(
            student, course.pk, item_id, text="My work", file=file, late_warned=True
        )
    for item_id in (waiting, graded):
        ids = course.pk, item_id, sam.pk
        grading_services.save_grade(
            teacher,
            *ids,
            points=Decimal("17.5"),
            feedback="Well argued",
            seen_version=grading_services.get_student_work(teacher, *ids).version,
        )
    grading_services.release_grades(teacher, course.pk, graded)

    announcement = announcement_services.add_announcement(
        teacher,
        course.pk,
        title="Room change",
        text="We meet in room 5.",
    ).pk
    announcement_services.update_announcement(
        teacher,
        course.pk,
        announcement,
        title="Room-change-with-a-long-title-that-does-not-fit-on-a-narrow-screen",
        text="# Heading\n\nWe meet in **room 6**.\n\n[Map](https://example.com)",
    )
    forum_services.set_forum(teacher, course.pk, is_on=True)
    discussion = forum_services.add_discussion(
        student,
        course.pk,
        title="Question-with-a-long-title-that-does-not-fit-on-a-narrow-screen",
        text="# Heading\n\nWhat is **a loop**?",
    ).pk
    replies = [
        forum_services.add_reply(user, course.pk, discussion, text="[Read this](https://example.com)").pk
        for user in (teacher, student, late)
    ]
    forum_services.delete_reply(late, course.pk, discussion, replies[2])
    lone_discussion = forum_services.add_discussion(
        student, course.pk, title="Nobody answered", text="Hello?"
    ).pk
    locked = forum_services.add_discussion(teacher, course.pk, title="Rules", text="Be kind.").pk
    for flag in ("is_pinned", "is_locked"):
        forum_services.set_flag(teacher, course.pk, locked, flag, True)
    quiz, closed_quiz, unused_quiz = [
        quiz_services.add_quiz(
            teacher,
            course.pk,
            section_id=section.pk,
            title=title,
            is_visible=True,
            instructions="Answer **all** questions",
            due_at=timezone.now() + timedelta(days=1),
            max_attempts=2,
        ).item_id
        for title in ("Short quiz", "Closed quiz", "Unused quiz")
    ]
    questions, _, unused_questions = [
        add_questions(teacher, course.pk, item_id)
        for item_id in (quiz, closed_quiz, unused_quiz)
    ]
    attempt, closed_attempt = [
        hand_in(student, course.pk, item_id) for item_id in (quiz, closed_quiz)
    ]
    Quiz.objects.filter(item=closed_quiz).update(due_at=timezone.now() - timedelta(days=1))

    course_services.turn_on_join_code(teacher, course.pk)
    completion_services.set_done(student, course.pk, items["page"], is_done=True)

    def get_version():
        return grading_services.get_weighting(teacher, course.pk).version

    names = "Homework", "Exams-with-a-long-name-that-does-not-fit-on-phones"
    grading_services.save_weights(
        teacher, course.pk, [(name, 50) for name in names], seen_version=get_version()
    )
    homework, exams = grading_services.get_weighting(teacher, course.pk).categories
    grading_services.save_item_categories(
        teacher, course.pk, {graded: homework.pk, quiz: exams.pk}, seen_version=get_version()
    )

    uid = urlsafe_base64_encode(force_bytes(late.pk))
    work = sam.submissions.first()
    everyone = [
        url("dashboard"),
        url("profile"),
        url("password_change"),
        url("join"),
        url("deadlines"),
        url("past_deadlines"),
        url("course_detail", course.pk),
        url("course_grades", course.pk),
        url("item_detail", course.pk, items["page"]),
        url("item_detail", course.pk, items["file"]),
        *(url("assignment_detail", course.pk, item_id) for item_id in assignments),
        url("quiz_detail", course.pk, quiz),
        url("quiz_detail", course.pk, closed_quiz),
        url("attempt_detail", course.pk, quiz, attempt),
        url("attempt_detail", course.pk, closed_quiz, closed_attempt),
        url("announcement_list", course.pk),
        url("forum", course.pk),
        url("discussion_create", course.pk),
        url("discussion_detail", course.pk, discussion),
        url("discussion_detail", course.pk, locked),
        url("announcement_detail", course.pk, announcement),
        "/nothing-here/",
    ]
    return {
        None: [
            url("home"),
            url("login"),
            url("password_reset"),
            url("password_reset_done"),
            url("password_reset_confirm", uid, default_token_generator.make_token(late)),
            url("password_reset_confirm", uid, "expired"),
        ],
        student: [
            *everyone,
            url("submit", course.pk, late_work),
            url("submit", course.pk, assignments[3]),
            url("submission_detail", course.pk, graded, work.pk),
            url("quiz_take", course.pk, quiz),
            url("post_edit", course.pk, discussion, replies[1]),
            url("reply_delete", course.pk, discussion, replies[1]),
            url("discussion_delete", course.pk, lone_discussion),
            url("user_list"),  # no access
        ],
        teacher: [
            *everyone,
            url("item_detail", course.pk, items["link"]),
            url("course_edit", course.pk),
            url("enrol", course.pk),
            url("section_create", course.pk),
            url("section_edit", course.pk, section.pk),
            *(url("item_edit", course.pk, item_id) for item_id in items.values()),
            url("item_create", course.pk, section.pk, "video"),
            url("item_delete", course.pk, items["file"]),
            url("assignment_create", course.pk, section.pk),
            url("assignment_edit", course.pk, graded),
            url("grade", course.pk, graded, sam.pk),
            url("grade", course.pk, late_work, sam.pk),
            url("grade_remove", course.pk, graded, sam.pk),
            url("grade_weights", course.pk),
            url("course_progress", course.pk),
            url("reply_delete", course.pk, discussion, replies[1]),
            url("discussion_delete", course.pk, discussion),
            url("course_log", course.pk),
            url("join_code", course.pk),
            url("announcement_create", course.pk),
            url("announcement_edit", course.pk, announcement),
            url("announcement_delete", course.pk, announcement),
            url("quiz_create", course.pk, section.pk),
            url("quiz_edit", course.pk, quiz),
            url("quiz_preview", course.pk, quiz),
            url("quiz_detail", course.pk, unused_quiz),
            url("question_create", course.pk, quiz, "choice"),
            *(url("question_edit", course.pk, quiz, question) for question in questions),
            url("question_edit", course.pk, unused_quiz, unused_questions[0]),
            url("question_delete", course.pk, quiz, questions[0]),
        ],
        admin: [
            url("course_list"),
            url("course_create"),
            url("course_copy", course.pk),
            url("course_edit", course.pk),
            url("category_list"),
            url("category_edit", category.pk),
            url("enrol", course.pk) + "?q=a",
            url("user_list"),
            url("user_create"),
            url("user_import"),
            url("user_edit", teacher.pk),
            url("full_log"),
            url("full_log") + "?action=unknown",
        ],
    }


@pytest.fixture
def open_browser(live_server, people, browser_name):
    """Yields each person's pages with a browser signed in as that person."""
    sessions = []
    for user, addresses in people.items():
        client = Client()
        if user:
            client.force_login(user)
        cookies = [
            {"name": name, "value": morsel.value, "url": live_server.url}
            for name, morsel in client.cookies.items()
        ]
        sessions.append((user.name if user else "Nobody", cookies, addresses))
    # Django refuses database access from here on.
    with sync_playwright() as playwright:
        browser = getattr(playwright, browser_name).launch()

        def open_browser(viewport):
            for name, cookies, addresses in sessions:
                context = browser.new_context(
                    base_url=live_server.url,
                    viewport=viewport,
                    reduced_motion="reduce",  # do not check pages halfway an animation
                )
                context.add_cookies(cookies)
                page = context.new_page()
                page.set_default_timeout(5_000)
                yield name, page, addresses

        yield open_browser
        browser.close()


def find_violations(page):
    violations = Axe().run(page, options=WCAG).response["violations"]
    return [
        f"{violation['id']} at {node['target']}: {node['failureSummary']}"
        for violation in violations
        for node in violation["nodes"]
    ]


@pytest.mark.parametrize("viewport", [DESKTOP, NARROW], ids=["desktop", "narrow"])
def test_core_pages(open_browser, viewport):
    problems = []
    for name, page, addresses in open_browser(viewport):
        titles = {}
        for address in addresses:
            assert page.goto(address).status < 500, address
            assert "/sign-in/" not in page.url or address == url("login")
            where = f"{name} on {address}"
            problems += [f"{where}: {violation}" for violation in find_violations(page)]
            if page.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
                problems.append(f"{where}: scrolls sideways")
            if page.locator("h1").count() != 1:
                problems.append(f"{where}: needs one main heading")
            titles.setdefault(page.title(), set()).add(page.locator("h1").inner_text())
        problems += [
            f"{name} sees the same title for {pages}: {title}"
            for title, pages in titles.items()
            if len(pages) > 1
        ]
    assert not problems, "\n".join(problems)


def test_form_mistakes_are_announced(open_browser):
    """The message is tied to its field, so a screen reader reads both."""
    for name, page, addresses in open_browser(DESKTOP):
        if name != "Tess":
            continue
        page.goto(next(address for address in addresses if re.search(r"/grades/\d+/$", address)))
        page.get_by_label("Points").fill("99")
        page.get_by_role("button", name="Save grade").click()
        field = page.get_by_label("Points")
        assert field.get_attribute("aria-invalid") == "true"
        described_by = field.get_attribute("aria-describedby").split()
        texts = [page.locator(f"[id='{id}']").inner_text() for id in described_by]
        assert any("between 0 and 20" in text for text in texts)
        assert not find_violations(page)


def test_an_edit_conflict_is_accessible(open_browser):
    for viewport in (DESKTOP, NARROW):
        for name, page, addresses in open_browser(viewport):
            if name != "Tess":
                continue
            page.goto(next(address for address in addresses if "/sections/" in address and "new" not in address))
            page.locator("[name=form_version]").evaluate("field => { field.value = 'old' }")
            page.get_by_label("Title").fill("Mine")
            page.get_by_role("button", name="Save").click()
            assert "Nothing was saved" in page.get_by_role("alert").inner_text()
            assert page.get_by_role("heading", name="Present values").is_visible()
            assert page.get_by_label("Title").input_value() == "Mine"
            assert not find_violations(page)
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")


def test_the_result_of_a_pasted_list_is_accessible(open_browser):
    good = "Ayşe Kaya\tayse@example.com\nSam\tsam@example.com"
    for viewport in (DESKTOP, NARROW):
        for name, page, _ in open_browser(viewport):
            if name != "Ada":
                continue
            page.goto(url("user_import"))
            page.get_by_label("Enrol them as students in").select_option(index=1)
            for people in (f"{good}\nX\ta-long-address-without-an-at-sign.example.com", good):
                page.get_by_label("People", exact=True).fill(people)
                page.get_by_role("button", name="Check list").click()
                if people == good:
                    assert "New accounts: 1." in page.get_by_role("status").inner_text()
                    assert page.get_by_role("button", name="Save this list").is_visible()
                else:
                    assert "Line 3" in page.get_by_role("alert").inner_text()
                assert not find_violations(page)
                assert not page.evaluate(
                    "document.documentElement.scrollWidth > window.innerWidth"
                )


def test_keyboard(open_browser, browser_name):
    """Everything can be reached with Tab, in order, with visible focus."""
    # In Safari, Tab alone skips links and buttons unless a setting is changed.
    key = "Alt+Tab" if browser_name == "webkit" else "Tab"
    describe = """() => {
        const e = document.activeElement, s = getComputedStyle(e), box = e.getBoundingClientRect();
        return {
            index: [...document.querySelectorAll('*')].indexOf(e),
            tag: e.tagName, text: (e.innerText || e.name || '').trim(),
            visible: s.outlineStyle !== 'none' || s.boxShadow !== 'none',
            onScreen: box.bottom > 0 && box.top < innerHeight,
        };
    }"""
    count = """[...document.querySelectorAll('a[href], button, input, select, textarea, [tabindex="0"]')]
        .filter(e => e.type !== 'hidden' && !e.disabled)
        // Tab stops once at a group of radio buttons; the arrow keys do the rest.
        .filter((e, i, all) => e.type !== 'radio' || all.findIndex(o => o.name === e.name) === i)
        .length"""
    problems = []
    for name, page, addresses in open_browser(DESKTOP):
        for address in addresses:
            page.goto(address)
            # Start at the top, also on pages that focus their first field. WebKit does
            # that a moment after loading.
            page.wait_for_function(
                "[...document.querySelectorAll('[autofocus]')].every(e => e === document.activeElement)"
            )
            page.evaluate("document.body.tabIndex = -1; document.body.focus()")
            expected, seen = page.evaluate(count), []
            # A date field has up to 7 stops. The loop ends once it is back at the start.
            for _ in range(expected + 10):
                page.keyboard.press(key)
                focus = page.evaluate(describe)
                for _ in range(10):  # WebKit scrolls a moment later
                    if focus["onScreen"]:
                        break
                    page.wait_for_timeout(100)
                    focus = page.evaluate(describe)
                if focus["tag"] == "BODY" or (seen and focus["index"] == seen[0]["index"]):
                    break
                seen.append(focus)
            where = f"{name} on {address}"
            order = [focus["index"] for focus in seen]
            if seen[0]["text"] != "Skip to content":
                problems.append(f"{where}: starts at {seen[0]}")
            if len(set(order)) != expected or order != sorted(order):
                problems.append(f"{where}: reached {len(set(order))} of {expected}")
            for previous, focus in zip([None, *seen], seen):
                # The browser itself marks the parts of a date field.
                same_field = previous and previous["index"] == focus["index"]
                if not (focus["onScreen"] and (focus["visible"] or same_field)):
                    problems.append(f"{where}: {focus}")
    assert not problems, "\n".join(problems)
