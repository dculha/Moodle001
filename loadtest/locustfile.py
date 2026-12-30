"""What the simulated people do. Started by run.py.

Of 50 people, 44 are students in the large course, 5 are teachers and 1 is an
admin. They wait 1 to 5 seconds between clicks. A page counts as failed if it
is not the page that was asked for, for example the sign-in page.
"""

import itertools
import os
import random
import re

from locust import HttpUser, between, events, task

PASSWORD = "load-test-passphrase"
TARGET_MS = 1000
UPLOAD = b"%PDF-1.7 " + os.urandom(500_000)


def allow_cookies_over_http(response, **kwargs):
    headers = response.raw._original_response.msg
    cookies = headers.get_all("Set-Cookie", [])
    del headers["Set-Cookie"]
    for cookie in cookies:
        headers["Set-Cookie"] = cookie.replace("; Secure", "")


class Person(HttpUser):
    abstract = True
    wait_time = between(1, 5)
    course = "/courses/1/"

    def on_start(self):
        # The site only sends its cookies over HTTPS, which this test does not use.
        self.client.hooks["response"].append(allow_cookies_over_http)
        page = self.open("/sign-in/", "Sign in", name="Sign-in page")
        self.send(
            "/sign-in/",
            page,
            {"username": self.email, "password": PASSWORD},
            expected="Your courses",
            name="Signing in",
        )

    def open(self, address, expected, *, name):
        with self.client.get(address, name=name, catch_response=True) as response:
            return self.check(response, expected)

    def send(self, address, form_page, data, *, expected, name, files=None):
        """Fill in the form that was on the page."""
        token = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', form_page)
        data = data | {"csrfmiddlewaretoken": token[1] if token else ""}
        with self.client.post(
            address, data, files=files, name=name, catch_response=True
        ) as response:
            return self.check(response, expected)

    def check(self, response, expected):
        if response.status_code != 200:
            response.failure(f"Status {response.status_code}")
        elif expected not in response.text:
            response.failure(f"The page does not say “{expected}”")
        return response.text or ""

    def open_course(self):
        page = self.open(self.course, "Content", name="Course page")
        return re.findall(r'href="(/courses/\d+/items/\d+/)">Assignment (\d+)<', page), page


class Student(Person):
    fixed_count = 44
    numbers = itertools.count()

    def on_start(self):
        self.email = f"student{next(self.numbers)}@example.com"
        super().on_start()

    @task(3)
    def open_dashboard(self):
        self.open("/dashboard/", "Recent announcements", name="Dashboard")

    @task(2)
    def view_deadlines(self):
        self.open("/deadlines/", "Not submitted", name="Deadlines")

    @task(2)
    def read_announcements(self):
        self.open(f"{self.course}announcements/", "Some <strong>news", name="Announcements")

    @task(5)
    def read_assignment(self):
        assignments, _ = self.open_course()
        self.wait()
        address, _ = random.choice(assignments)
        self.open(address, "Your work", name="Assignment page (student)")

    @task(3)
    def read_page(self):
        _, page = self.open_course()
        self.wait()
        address = random.choice(re.findall(r'href="(/courses/\d+/items/\d+/)">Reading<', page))
        self.open(address, "Some <strong>text", name="Text page")

    @task(2)
    def discuss(self):
        page = self.open(f"{self.course}forum/", "Start a discussion", name="Forum")
        self.wait()
        address = random.choice(re.findall(r'href="(/courses/\d+/forum/\d+/)"', page))
        page = self.open(address, "<strong>thoughts", name="Discussion")
        if random.random() < 0.5:
            self.wait()
            self.send(
                address, page, {"text": "I agree."}, expected="I agree.", name="Posting a reply"
            )

    @task(2)
    def mark_as_done(self):
        _, page = self.open_course()
        self.wait()
        address = random.choice(re.findall(r'action="(/courses/\d+/items/\d+/(?:not-)?done/)"', page))
        self.send(address, page, {}, expected=" done", name="Marking as done")

    @task(1)
    def download_slides(self):
        _, page = self.open_course()
        address = random.choice(re.findall(r'href="(/courses/\d+/items/\d+/download/)"', page))
        with self.client.get(address, name="Download 1 MB", catch_response=True) as response:
            if len(response.content or b"") < 1_000_000:
                response.failure("Incomplete download")

    @task(3)
    def view_grades(self):
        self.open(f"{self.course}grades/", "Your result", name="Own grades")

    @task(2)
    def submit(self):
        assignments, _ = self.open_course()
        item, _ = random.choice([item for item in assignments if int(item[1]) > 12])
        address = item.replace("/items/", "/assignments/") + "submit/"
        form = self.open(address, "Enter text, choose a file", name="Submission form")
        self.wait()
        self.send(
            address,
            form,
            {"text": "My work"},
            files={"file": ("work.pdf", UPLOAD)},
            expected="Your work was submitted",
            name="Submitting 0.5 MB",
        )


    @task(2)
    def take_quiz(self):
        _, page = self.open_course()
        item = re.search(r'href="(/courses/\d+/items/\d+/)">Open quiz<', page)[1]
        address = item.replace("/items/", "/quizzes/")
        page = self.open(address, "Your attempts", name="Quiz page (student)")
        if "Try again" not in page:
            return  # all attempts are used
        form = self.open(f"{address}take/", "Hand in", name="Quiz form")
        self.wait()
        data = dict(re.findall(r'type="hidden" name="(version|used)" value="(\w+)"', form))
        for name, value in re.findall(r'type="radio" name="([\w-]+)" id="[\w-]+" value="(\d+)"', form):
            data[name] = value  # the last option
        for name in re.findall(r'type="text" name="([\w-]+)"', form):
            data[name] = "yes"
        self.send(
            f"{address}take/", form, data, expected="Score: 10 of 20", name="Handing in a quiz"
        )


class Teacher(Person):
    fixed_count = 5
    email = "teacher0@example.com"  # all grade the large course at once

    @task(2)
    def open_course_page(self):
        self.open_course()

    @task(2)
    def view_gradebook(self):
        self.open(f"{self.course}grades/", "Weights: ", name="Gradebook, 100 students")

    @task(1)
    def download_grades(self):
        address = f"{self.course}grades/export/"
        name = "Excel file, 100 students"
        with self.client.get(address, name=name, catch_response=True) as response:
            if not (response.content or b"").startswith(b"PK"):
                response.failure("Not an Excel file")

    @task(1)
    def view_progress(self):
        self.open(f"{self.course}progress/", "Student 99", name="Progress, 100 students")

    @task(1)
    def view_quiz_results(self):
        _, page = self.open_course()
        item = re.search(r'href="(/courses/\d+/items/\d+/)">Open quiz<', page)[1]
        address = item.replace("/items/", "/quizzes/")
        self.open(address, "Best score", name="Quiz results, 100 students")

    @task(1)
    def post_announcement(self):
        address = f"{self.course}announcements/new/"
        form = self.open(address, "Post announcement", name="Announcement form")
        self.wait()
        self.send(
            address,
            form,
            {"title": "News", "text": "Some **news** to read."},
            expected="was posted",
            name="Posting an announcement",
        )

    @task(1)
    def view_log(self):
        self.open(f"{self.course}log/?person=student1", "Grade released", name="Course log")

    @task(4)
    def grade(self):
        assignments, _ = self.open_course()
        item, _ = random.choice([item for item in assignments if 9 < int(item[1]) <= 12])
        address = item.replace("/items/", "/assignments/")
        page = self.open(address, "Student work", name="Assignment page (teacher)")
        students = re.findall(r'href="(/courses/\d+/assignments/\d+/grades/\d+/)"', page)
        if not students:
            return
        self.wait()
        student = random.choice(students)
        form = self.open(student, "Save grade", name="Grading form")
        seen = re.search(r'name="seen_version" value="([^"]*)"', form)
        version = re.search(r'name="form_version" value="([^"]*)"', form)
        self.wait()
        self.send(
            student,
            form,
            {
                "points": str(random.randint(0, 40) / 2),
                "feedback": "Good",
                "seen_version": seen[1] if seen else "",
                "form_version": version[1] if version else "",
            },
            expected="was saved",
            name="Saving a grade",
        )


class Admin(Person):
    fixed_count = 1
    email = "admin0@example.com"

    @task
    def list_users(self):
        self.open("/users/?q=student", "Users", name="User list")

    @task
    def view_log(self):
        self.open("/log/?course=C1&person=student1", "Grade released", name="Whole log")

    @task
    def list_courses(self):
        self.open("/courses/", "Course 0", name="Course list")


@events.quitting.add_listener
def decide(environment, **kwargs):
    total = environment.stats.total
    p95 = total.get_response_time_percentile(0.95) or 0
    passed = total.num_requests > 0 and total.num_failures == 0 and p95 <= TARGET_MS
    print(
        f"{'PASSED' if passed else 'FAILED'}: {total.num_requests} requests, "
        f"{total.num_failures} failed, 95% within {p95} ms (target {TARGET_MS} ms), "
        f"slowest {total.max_response_time:.0f} ms"
    )
    environment.process_exit_code = 0 if passed else 1
