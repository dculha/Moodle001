"""Use cases: permission checks and transactions live here."""

from collections import Counter

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from audit import services as audit
from audit.models import Action
from courses.models import Role
from courses.policy import require_change, require_participant, require_view

from .models import Discussion, Forum, Post
from .rules import (
    can_delete_discussion,
    can_delete_reply,
    can_edit_post,
    check_accepts_replies,
)

FLAGS = {"is_pinned", "is_locked"}


def is_forum_on(course):
    return Forum.objects.filter(course=course, is_on=True).exists()


def can_open_forum(course, access):
    """Teachers also while it is off, to turn it on."""
    return access.can_manage or is_forum_on(course)


@transaction.atomic
def set_forum(actor, course_id, *, is_on):
    """Turning it off keeps the discussions."""
    course, _ = require_change(actor, course_id)
    Forum.objects.update_or_create(course=course, defaults={"is_on": is_on})


# Reading


def list_discussions(actor, course_id):
    """Pinned ones first, then those with the latest post."""
    course, _ = _require_forum(actor, course_id)
    return _find_discussions(course).order_by("-is_pinned", "-last_post_at", "-pk")


def get_discussion(actor, course_id, discussion_id):
    course, _ = _require_forum(actor, course_id)
    return get_object_or_404(_find_discussions(course), pk=discussion_id)


def list_posts(actor, course_id, discussion_id):
    """The opening post and then the replies, oldest first."""
    discussion = get_discussion(actor, course_id, discussion_id)
    return discussion.posts.select_related("author").order_by("pk")


def get_post(actor, course_id, discussion_id, post_id):
    """A post that is not deleted."""
    posts = list_posts(actor, course_id, discussion_id).filter(is_deleted=False)
    return get_object_or_404(posts, pk=post_id)


def get_author_labels(actor, course_id, posts):
    """Tells teachers and admins apart from students, who could take their names."""
    course, _ = require_view(actor, course_id)
    authors = {post.author_id: post.author for post in posts}
    teachers = set(
        course.enrolments.filter(
            user__in=authors, role=Role.TEACHER, is_active=True
        ).values_list("user_id", flat=True)
    )
    labels = {pk: "Administrator" for pk, author in authors.items() if author.is_admin}
    return labels | {pk: "Teacher" for pk in teachers}


# Taking part


@transaction.atomic
def add_discussion(actor, course_id, *, title, text):
    course, _ = _require_forum(actor, course_id, require_participant)
    discussion = Discussion.objects.create(course=course, title=title)
    _add_post(actor, discussion, text, is_opening=True)
    return discussion


@transaction.atomic
def add_reply(actor, course_id, discussion_id, *, text):
    _require_forum(actor, course_id, require_participant)
    discussion = get_discussion(actor, course_id, discussion_id)
    check_accepts_replies(discussion.is_locked)
    return _add_post(actor, discussion, text)


@transaction.atomic
def update_post(actor, course_id, discussion_id, post_id, *, text, title=None):
    """Authors only. An opening post also takes a new title for the discussion."""
    _require_forum(actor, course_id, require_participant)
    post = get_post(actor, course_id, discussion_id, post_id)
    if not can_edit_post(is_author=post.author_id == actor.pk, is_deleted=post.is_deleted):
        raise PermissionDenied("Only the author can edit a post.")
    discussion = post.discussion
    if not post.is_opening or title is None:
        title = discussion.title
    if (title, text) != (discussion.title, post.text):
        discussion.title, post.text = title, text
        discussion.save(update_fields=["title"])
        post.edited_at = timezone.now()
        post.save(update_fields=["text", "edited_at"])
    return post


# Deleting and moderating


@transaction.atomic
def delete_reply(actor, course_id, discussion_id, post_id):
    """Clear a reply but keep its place."""
    course, access = _require_forum(actor, course_id, require_participant)
    post = get_post(actor, course_id, discussion_id, post_id)
    if post.is_opening:
        raise Http404("This is not a reply.")
    is_author = post.author_id == actor.pk
    if not can_delete_reply(
        is_author=is_author, can_manage=access.can_manage, is_deleted=post.is_deleted
    ):
        raise PermissionDenied("Only the author or a teacher can delete a reply.")
    post.text, post.is_deleted = "", True
    post.save(update_fields=["text", "is_deleted"])
    if not is_author:
        audit.record(
            actor,
            Action.POST_DELETED,
            subject=post.author,
            course=course,
            item=post.discussion.title,
        )


@transaction.atomic
def delete_discussion(actor, course_id, discussion_id):
    course, access = _require_forum(actor, course_id, require_participant)
    discussion = get_discussion(actor, course_id, discussion_id)
    is_author = discussion.author_id == actor.pk
    if not (is_author or access.can_manage):
        raise PermissionDenied("Only the author or a teacher can delete a discussion.")
    if not can_delete_discussion(
        is_author=is_author,
        can_manage=access.can_manage,
        has_replies=discussion.reply_count > 0,
    ):
        raise ValidationError("This discussion has replies, so only a teacher can delete it.")
    posts = discussion.posts.filter(is_deleted=False).select_related("author").order_by("pk")
    lost = Counter(post.author for post in posts if post.author_id != actor.pk)
    discussion.delete()
    audit.record_all(
        audit.build(
            actor,
            Action.DISCUSSION_DELETED,
            subject=author,
            course=course,
            item=discussion.title,
            details=f"{count} post{'' if count == 1 else 's'} by this person",
        )
        for author, count in lost.items()
    )
    return discussion


@transaction.atomic
def set_flag(actor, course_id, discussion_id, flag, value):
    """Pin or lock a discussion, or undo it."""
    if flag not in FLAGS:
        raise ValueError(f"Unknown flag {flag}.")
    _require_forum(actor, course_id, require_change)
    discussion = get_discussion(actor, course_id, discussion_id)
    setattr(discussion, flag, value)
    discussion.save(update_fields=[flag])
    return discussion


def _require_forum(actor, course_id, require=require_view):
    """Like `require`, but "not found" while the forum is off."""
    course, access = require(actor, course_id)
    if not is_forum_on(course):
        raise Http404("The forum is off.")
    return course, access


def _find_discussions(course):
    openings = Post.objects.filter(discussion=OuterRef("pk"), is_opening=True)
    is_present = Q(posts__is_deleted=False)
    return course.discussions.annotate(
        author_id=Subquery(openings.values("author_id")),
        author_name=Subquery(openings.values("author__name")),
        last_post_at=Max("posts__created_at", filter=is_present),
        reply_count=Count("posts", filter=is_present & Q(posts__is_opening=False)),
    )


def _add_post(actor, discussion, text, **extra):
    return Post.objects.create(
        discussion=discussion, author=actor, text=text, created_at=timezone.now(), **extra
    )
