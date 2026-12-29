"""Where modules built on courses plug in, so that courses never depends on them.

They register in their AppConfig.ready().
"""

from dataclasses import dataclass


class AnyCheck:
    """A yes-or-no question that other modules answer. One yes is enough."""

    def __init__(self):
        self._checks = []

    def register(self, check):
        self._checks.append(check)

    def __call__(self, *args):
        return any(check(*args) for check in self._checks)


# has_work(enrolment): does this enrolment have submissions or grades?
has_work = AnyCheck()

# Links on the course page, for everyone who can open it: label to URL name.
# The URL takes a course.
course_links = {}


@dataclass(frozen=True)
class ItemPages:
    """URL names of the pages for one type of item. `create` takes a course and
    a section; the others take a course and an item."""

    create: str
    detail: str
    edit: str


# Types of item whose details belong to another module.
external_item_pages = {}
