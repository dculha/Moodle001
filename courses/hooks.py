"""Where modules built on courses plug in, so that courses never depends on them.

They register in their AppConfig.ready().
"""

from collections.abc import Callable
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


@dataclass(frozen=True)
class CourseLink:
    """`page` is the name of a URL that takes a course. `is_shown` takes the course
    and the user's access to it."""

    label: str
    page: str
    is_shown: Callable = lambda course, access: True


# Links on the course page, for everyone who can open it.
course_links = []


@dataclass(frozen=True)
class Panel:
    """A part of a page. The template gets what `get_entries` returns as `entries`,
    and everything else that the page has."""

    template: str
    get_entries: Callable


def get_panels(panels, *args):
    """What the templates need to show the panels."""
    return [
        {"template": panel.template, "entries": panel.get_entries(*args)} for panel in panels
    ]


# On the course page, above the content. `get_entries` takes the actor and the
# ID of a course that they can open.
course_panels = []
# On the dashboard. `get_entries` takes the actor.
dashboard_panels = []
# Next to each item on the course page, and on the item's own page if it has one in
# this app. `get_entries` takes the same as for course_panels and is called once per
# page. The template also gets `item`, and on the item's own page `on_item_page`.
item_panels = []

# Short texts below the courses on the dashboard. Each takes the actor and returns
# the texts by course ID.
dashboard_notes = []

# Each is called with a `copying.CourseCopy`, in the transaction that copies a course,
# to copy what the module keeps about the course's items.
course_copied = []


@dataclass(frozen=True)
class ItemPages:
    """URL names of the pages for one type of item. `create` takes a course and
    a section; the others take a course and an item."""

    create: str
    detail: str
    edit: str


# Types of item whose details belong to another module.
external_item_pages = {}
