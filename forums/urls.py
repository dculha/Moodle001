from django.urls import path

from . import views

FORUM = "courses/<int:course_id>/forum"
DISCUSSION = f"{FORUM}/<int:discussion_id>"
POST = f"{DISCUSSION}/posts/<int:post_id>"

urlpatterns = [
    path(f"{FORUM}/", views.forum, name="forum"),
    path(f"{FORUM}/on/", views.forum_set, {"is_on": True}, name="forum_on"),
    path(f"{FORUM}/off/", views.forum_set, {"is_on": False}, name="forum_off"),
    path(f"{FORUM}/new/", views.discussion_create, name="discussion_create"),
    path(f"{DISCUSSION}/", views.discussion_detail, name="discussion_detail"),
    path(f"{DISCUSSION}/delete/", views.discussion_delete, name="discussion_delete"),
    *(
        path(
            f"{DISCUSSION}/{action}/",
            views.discussion_set_flag,
            {"flag": flag, "value": value},
            name=f"discussion_{action}",
        )
        for action, flag, value in (
            ("pin", "is_pinned", True),
            ("unpin", "is_pinned", False),
            ("lock", "is_locked", True),
            ("unlock", "is_locked", False),
        )
    ),
    path(f"{POST}/edit/", views.post_edit, name="post_edit"),
    path(f"{POST}/delete/", views.reply_delete, name="reply_delete"),
]
