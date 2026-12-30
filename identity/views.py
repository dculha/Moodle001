from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from . import services
from .forms import ProfileForm, UserForm
from .hooks import profile_panels, user_list_links
from .policy import require_admin

USERS_PER_PAGE = 25


@require_http_methods(["GET", "POST"])
def profile(request):
    form = ProfileForm(request.POST or None, initial={"name": request.user.name})
    if form.is_valid():
        services.update_profile(request.user, **form.cleaned_data)
        messages.success(request, "Your profile was saved.")
        return redirect("profile")
    panels = [
        {"template": template, "entries": get_entries(request.user)}
        for template, get_entries in profile_panels
    ]
    return render(request, "identity/profile.html", {"form": form, "panels": panels})


@require_GET
def user_list(request):
    search = request.GET.get("q", "").strip()
    users = services.list_users(request.user, search)
    page = Paginator(users, USERS_PER_PAGE).get_page(request.GET.get("page"))
    context = {"page": page, "search": search, "links": user_list_links}
    return render(request, "identity/user_list.html", context)


@require_http_methods(["GET", "POST"])
def user_create(request):
    require_admin(request.user)
    form = UserForm(request.POST or None)
    if form.is_valid():
        try:
            user, email_sent = services.create_user(
                request.user,
                **form.cleaned_data,
                build_absolute_uri=request.build_absolute_uri,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if email_sent:
                messages.success(request, f"{user.name} was created and emailed a sign-in link.")
            else:
                messages.warning(
                    request,
                    f"{user.name} was created, but the email could not be sent. "
                    "They can choose a password through “Forgot your password?”.",
                )
            return redirect("user_list")
    return render(request, "identity/user_form.html", {"form": form})


@require_http_methods(["GET", "POST"])
def user_edit(request, user_id):
    managed_user = services.get_user(request.user, user_id)
    values = services.get_user_values(managed_user)
    form = UserForm(request.POST or None, initial=values)
    form.track(values)
    if form.is_valid():
        try:
            user, email_sent = services.update_user(
                request.user,
                user_id,
                **form.cleaned_data,
                form_version=form.form_version,
                build_absolute_uri=request.build_absolute_uri,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if email_sent is None:
                messages.success(request, f"{user.name} was saved.")
            elif email_sent:
                messages.success(
                    request, f"{user.name} was saved and emailed a new sign-in link."
                )
            else:
                messages.warning(
                    request,
                    f"{user.name} was saved, but the email could not be sent. "
                    "They can choose a password through “Forgot your password?”.",
                )
            return redirect("user_list")
    return render(
        request, "identity/user_form.html", {"form": form, "managed_user": managed_user}
    )


@require_http_methods(["GET", "POST"])
def user_set_active(request, user_id, is_active):
    if request.method == "GET":  # returning here from sign-in; changes nothing
        return redirect("user_edit", user_id=user_id)
    try:
        user = services.set_user_active(request.user, user_id, is_active=is_active)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        action = "reactivated" if is_active else "suspended"
        messages.success(request, f"{user.name} was {action}.")
    return redirect("user_edit", user_id=user_id)
