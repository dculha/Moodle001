from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from courses.policy import require_manage

from . import services


@require_http_methods(["GET", "POST"])
def item_set_done(request, course_id, item_id, is_done):
    if request.method == "POST":
        try:
            services.set_done(request.user, course_id, item_id, is_done=is_done)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        if "on_item_page" in request.POST:
            return redirect("item_detail", course_id, item_id)
    return redirect(reverse("course_detail", args=[course_id]) + f"#item-{item_id}")


@require_GET
def course_progress(request, course_id):
    course, _ = require_manage(request.user, course_id)
    context = {"course": course, **services.get_progress_table(request.user, course_id)}
    return render(request, "completion/progress.html", context)
