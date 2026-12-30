from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from identity.policy import require_admin

from . import content, services
from .copying import copy_course
from .forms import (
    AdminCourseForm,
    CategoryForm,
    CopyCourseForm,
    EnrolForm,
    EnrolStudentForm,
    ImportForm,
    JoinForm,
    NewCourseForm,
    TeacherCourseForm,
)
from .hooks import (
    course_links,
    course_panels,
    dashboard_notes,
    dashboard_panels,
    get_panels,
    item_panels,
)
from .importing import ListChanged, import_people, plan_import
from .models import Category, ItemType, Role
from .policy import require_manage, require_view
from .rules import format_join_code

COURSES_PER_PAGE = 25
MAX_SEARCH_RESULTS = 20


@require_GET
def dashboard(request):
    enrolments = list(services.list_own_enrolments(request.user))
    notes = [get_notes(request.user) for get_notes in dashboard_notes]
    for enrolment in enrolments:
        pk = enrolment.course_id
        enrolment.notes = [by_course[pk] for by_course in notes if pk in by_course]
    context = {"enrolments": enrolments, "panels": get_panels(dashboard_panels, request.user)}
    return render(request, "dashboard.html", context)


# Joining with a code


@require_http_methods(["GET", "POST"])
def join(request):
    form = JoinForm(request.POST or None)
    if form.is_valid():
        try:
            course = services.join_course(request.user, form.cleaned_data["code"])
        except ValidationError as error:
            form.add_error("code", error)
        else:
            messages.success(request, f"You joined {course.title}.")
            return redirect("course_detail", course.pk)
    return render(request, "courses/join.html", {"form": form})


@require_http_methods(["GET", "POST"])
def join_code(request, course_id):
    course, access = require_manage(request.user, course_id)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "off":
                services.turn_off_join_code(request.user, course_id)
                messages.success(request, "The join code was turned off.")
            elif action in ("on", "replace"):
                services.turn_on_join_code(
                    request.user, course_id, replace=action == "replace"
                )
                messages.success(request, "The join code is on.")
        except ValidationError as error:
            messages.error(request, error.messages[0])
        return redirect("join_code", course_id)
    code = format_join_code(course.join_code) if course.join_code else None
    context = {"course": course, "access": access, "code": code}
    return render(request, "courses/join_code.html", context)


# Categories


@require_http_methods(["GET", "POST"])
def category_list(request):
    categories = services.list_categories(request.user)
    form = CategoryForm(request.POST or None)
    if form.is_valid():
        try:
            category = services.create_category(request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{category.name} was added.")
            return redirect("category_list")
    return render(
        request, "courses/category_list.html", {"categories": categories, "form": form}
    )


@require_http_methods(["GET", "POST"])
def category_edit(request, category_id):
    category = services.get_category(request.user, category_id)
    form = CategoryForm(request.POST or None, initial={"name": category.name})
    if form.is_valid():
        try:
            services.rename_category(request.user, category_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The category was renamed.")
            return redirect("category_list")
    return render(request, "courses/category_form.html", {"form": form, "category": category})


@require_http_methods(["GET", "POST"])
def category_delete(request, category_id):
    if request.method == "POST":
        try:
            category = services.delete_category(request.user, category_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{category.name} was deleted.")
    return redirect("category_list")


# Courses


@require_GET
def course_list(request):
    search = request.GET.get("q", "").strip()
    courses = services.list_courses(request.user, search)
    page = Paginator(courses, COURSES_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "courses/course_list.html", {"page": page, "search": search})


@require_http_methods(["GET", "POST"])
def course_create(request):
    require_admin(request.user)
    form = NewCourseForm(request.POST or None)
    if form.is_valid():
        try:
            course = services.create_course(request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"{course.title} was created. Students cannot see it yet.")
            return redirect("course_detail", course_id=course.pk)
    context = {"form": form, "has_categories": Category.objects.exists()}
    return render(request, "courses/course_form.html", context)


@require_http_methods(["GET", "POST"])
def course_copy(request, course_id):
    require_admin(request.user)
    source, _ = require_view(request.user, course_id)
    initial = {name: getattr(source, name) for name in ("category", "title", "description")}
    form = CopyCourseForm(request.POST or None, initial=initial)
    if form.is_valid():
        try:
            copy = copy_course(request.user, course_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(
                request,
                f"{source.title} was copied. Students cannot see the copy yet. "
                "Enrol a teacher, and check the due dates before making it visible.",
            )
            if copy.left_out:
                titles = ", ".join(f"“{title}”" for title in copy.left_out)
                messages.warning(request, f"Left out, because the file is missing: {titles}.")
            return redirect("course_detail", course_id=copy.target.pk)
    return render(request, "courses/course_copy.html", {"form": form, "course": source})


@require_GET
def course_detail(request, course_id):
    course, access = require_view(request.user, course_id)
    context = {
        "course": course,
        "access": access,
        "sections": content.list_sections(request.user, course_id),
        "item_types": ItemType.choices,
        "course_links": [link for link in course_links if link.is_shown(course, access)],
        "panels": get_panels(course_panels, request.user, course_id),
        "item_panels": get_panels(item_panels, request.user, course_id),
    }
    if access.can_manage:
        context["participants"] = [
            {
                "enrolment": enrolment,
                "can_unenrol": access.can_change and access.can_manage_role(enrolment.role),
                "other_role": Role.STUDENT if enrolment.role == Role.TEACHER else Role.TEACHER,
            }
            for enrolment in services.list_participants(request.user, course_id)
        ]
    return render(request, "courses/course_detail.html", context)


@require_http_methods(["GET", "POST"])
def course_edit(request, course_id):
    course, access = require_manage(request.user, course_id)
    form_class = AdminCourseForm if access.is_admin else TeacherCourseForm
    initial = {name: getattr(course, name) for name in form_class.base_fields}
    form = form_class(request.POST or None, initial=initial)
    form.track(initial)
    if form.is_valid():
        try:
            services.update_course(
                request.user, course_id, form_version=form.form_version, **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "The course was saved.")
            return redirect("course_detail", course_id=course_id)
    context = {"form": form, "course": course, "has_categories": True}
    return render(request, "courses/course_form.html", context)


@require_http_methods(["GET", "POST"])
def course_set_archived(request, course_id, is_archived):
    if request.method == "POST":
        course = services.set_course_archived(request.user, course_id, is_archived=is_archived)
        action = "archived" if is_archived else "restored"
        messages.success(request, f"{course.title} was {action}.")
    return redirect("course_detail", course_id=course_id)


# Enrolment


@require_http_methods(["GET", "POST"])
def enrol(request, course_id):
    course, access = require_manage(request.user, course_id)
    form_class = EnrolForm if access.is_admin else EnrolStudentForm
    form = form_class(request.POST or None)
    if form.is_valid():
        try:
            enrolment = services.enrol(
                request.user, course_id, **{"role": Role.STUDENT, **form.cleaned_data}
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            role = enrolment.get_role_display().lower()
            messages.success(request, f"{enrolment.user.name} was enrolled as a {role}.")
            return redirect(request.get_full_path())  # keeps the search

    context = {"course": course, "access": access, "form": form}
    search = request.GET.get("q", "").strip()
    if access.is_admin and search:
        users = list(
            services.search_users_to_enrol(request.user, course_id, search)[
                : MAX_SEARCH_RESULTS + 1
            ]
        )
        context |= {
            "results": users[:MAX_SEARCH_RESULTS],
            "has_more": len(users) > MAX_SEARCH_RESULTS,
        }
    return render(request, "courses/enrol.html", {**context, "search": search})


@require_http_methods(["GET", "POST"])
def unenrol(request, course_id, enrolment_id):
    if request.method == "POST":
        try:
            enrolment = services.unenrol(request.user, course_id, enrolment_id)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{enrolment.user.name} was unenrolled.")
    return redirect("course_detail", course_id=course_id)


@require_http_methods(["GET", "POST"])
def change_role(request, course_id, enrolment_id, role):
    if request.method == "POST":
        try:
            enrolment = services.change_role(request.user, course_id, enrolment_id, role=role)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, f"{enrolment.user.name} is now a {role}.")
    return redirect("course_detail", course_id=course_id)


@require_http_methods(["GET", "POST"])
def user_import(request):
    """First shows what a pasted list would do, then does it."""
    require_admin(request.user)
    form = ImportForm(request.POST or None, initial={"course": request.GET.get("course")})
    plan = None
    if form.is_valid():
        course = form.cleaned_data["course"]
        values = {"text": form.cleaned_data["people"], "course_id": course and course.pk}
        try:
            if request.POST.get("action") == "save":
                plan = import_people(
                    request.user,
                    **values,
                    seen_version=request.POST.get("seen_version"),
                    site=request.build_absolute_uri("/").rstrip("/"),
                )
                messages.success(request, _describe_import(plan))
                if plan.course:
                    return redirect("course_detail", plan.course.pk)
                return redirect("user_list")
            plan = plan_import(request.user, **values)
        except ListChanged as error:
            plan = error.plan
            form.add_error(None, error.messages[0])
        except ValidationError as error:
            form.add_error(None, error)
    return render(request, "courses/user_import.html", {"form": form, "plan": plan})


def _describe_import(plan):
    done = []
    if plan.new_count:
        done.append(f"{_count(plan.new_count, 'user')} added and invited by email")
    if plan.enrol_count:
        done.append(f"{_count(plan.enrol_count, 'student')} enrolled")
    return f"{', '.join(done)}."


def _count(number, noun):
    return f"{number} {noun}{'' if number == 1 else 's'}"
