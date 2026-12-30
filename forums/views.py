from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from courses.policy import require_view
from courses.rendering import render_markdown

from . import services
from .forms import DiscussionForm, PostForm
from .rules import can_delete_discussion, can_delete_reply, can_edit_post

DISCUSSIONS_PER_PAGE = 25
POSTS_PER_PAGE = 50


def _to_post(request, course_id, post):
    """Go to the page of the discussion that has the post."""
    posts = services.list_posts(request.user, course_id, post.discussion_id)
    number = (posts.filter(pk__lt=post.pk).count()) // POSTS_PER_PAGE + 1
    page = reverse("discussion_detail", args=[course_id, post.discussion_id])
    return redirect(f"{page}?page={number}#post-{post.pk}")


@require_GET
def forum(request, course_id):
    course, access = require_view(request.user, course_id)
    if not services.can_open_forum(course, access):
        raise Http404("The forum is off.")
    context = {"course": course, "access": access, "is_on": services.is_forum_on(course)}
    if context["is_on"]:
        discussions = services.list_discussions(request.user, course_id)
        paginator = Paginator(discussions, DISCUSSIONS_PER_PAGE)
        context["page"] = paginator.get_page(request.GET.get("page"))
    return render(request, "forums/forum.html", context)


@require_http_methods(["GET", "POST"])
def forum_set(request, course_id, is_on):
    if request.method == "POST":
        try:
            services.set_forum(request.user, course_id, is_on=is_on)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"The forum is {'on' if is_on else 'off'}.")
    return redirect("forum", course_id)


@require_http_methods(["GET", "POST"])
def discussion_create(request, course_id):
    course, access = require_view(request.user, course_id)
    if not services.is_forum_on(course):
        raise Http404("The forum is off.")
    form = DiscussionForm(request.POST or None)
    if form.is_valid():
        try:
            discussion = services.add_discussion(request.user, course_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect("discussion_detail", course_id, discussion.pk)
    context = {"course": course, "form": form, "heading": "Start a discussion"}
    return render(request, "forums/form.html", context)


@require_http_methods(["GET", "POST"])
def discussion_detail(request, course_id, discussion_id):
    """Shows the discussion and takes replies."""
    course, access = require_view(request.user, course_id)
    discussion = services.get_discussion(request.user, course_id, discussion_id)
    form = PostForm(request.POST or None)
    if form.is_valid():
        try:
            post = services.add_reply(
                request.user, course_id, discussion_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)  # keeps what was typed
        else:
            return _to_post(request, course_id, post)
    posts = services.list_posts(request.user, course_id, discussion_id)
    page = Paginator(posts, POSTS_PER_PAGE).get_page(request.GET.get("page"))
    labels = services.get_author_labels(request.user, course_id, page.object_list)
    rows = []
    for post in page.object_list:
        who = {"is_author": post.author_id == request.user.pk, "is_deleted": post.is_deleted}
        rows.append(
            {
                "post": post,
                "text": render_markdown(post.text),
                "label": labels.get(post.author_id, ""),
                "can_edit": can_edit_post(**who),
                "can_delete": not post.is_opening
                and can_delete_reply(can_manage=access.can_manage, **who),
            }
        )
    context = {
        "course": course,
        "access": access,
        "discussion": discussion,
        "page": page,
        "rows": rows,
        "form": form,
        "can_delete": can_delete_discussion(
            is_author=discussion.author_id == request.user.pk,
            can_manage=access.can_manage,
            has_replies=discussion.reply_count > 0,
        ),
    }
    return render(request, "forums/discussion.html", context)


@require_http_methods(["GET", "POST"])
def discussion_delete(request, course_id, discussion_id):
    course, access = require_view(request.user, course_id)
    discussion = services.get_discussion(request.user, course_id, discussion_id)
    if request.method == "POST":
        try:
            services.delete_discussion(request.user, course_id, discussion_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect("discussion_detail", course_id, discussion_id)
        messages.success(request, f"{discussion.title} was deleted.")
        return redirect("forum", course_id)
    if not (access.can_manage or discussion.author_id == request.user.pk):
        raise PermissionDenied
    context = {"course": course, "discussion": discussion}
    return render(request, "forums/delete.html", context)


@require_http_methods(["GET", "POST"])
def discussion_set_flag(request, course_id, discussion_id, flag, value):
    if request.method == "POST":
        try:
            services.set_flag(request.user, course_id, discussion_id, flag, value)
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return redirect("discussion_detail", course_id, discussion_id)


@require_http_methods(["GET", "POST"])
def post_edit(request, course_id, discussion_id, post_id):
    course, _ = require_view(request.user, course_id)
    post = services.get_post(request.user, course_id, discussion_id, post_id)
    if post.author_id != request.user.pk:
        raise PermissionDenied
    form_class = DiscussionForm if post.is_opening else PostForm
    initial = {"title": post.discussion.title, "text": post.text}
    form = form_class(request.POST or None, initial=initial)
    if form.is_valid():
        try:
            services.update_post(
                request.user, course_id, discussion_id, post_id, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return _to_post(request, course_id, post)
    heading = "Edit discussion" if post.is_opening else "Edit reply"
    context = {"course": course, "form": form, "heading": heading, "post": post}
    return render(request, "forums/form.html", context)


@require_http_methods(["GET", "POST"])
def reply_delete(request, course_id, discussion_id, post_id):
    course, access = require_view(request.user, course_id)
    post = services.get_post(request.user, course_id, discussion_id, post_id)
    if post.is_opening:
        raise Http404("This is not a reply.")
    if request.method == "POST":
        try:
            services.delete_reply(request.user, course_id, discussion_id, post_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        return _to_post(request, course_id, post)
    if not (access.can_manage or post.author_id == request.user.pk):
        raise PermissionDenied
    context = {
        "course": course,
        "discussion": post.discussion,
        "post": post,
        "text": render_markdown(post.text),
    }
    return render(request, "forums/delete.html", context)
