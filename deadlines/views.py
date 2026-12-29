from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import services

DEADLINES_PER_PAGE = 25


@require_GET
def deadlines(request):
    overdue, upcoming = services.list_upcoming(request.user)
    context = {"overdue": overdue, "upcoming": upcoming, "today": timezone.localdate()}
    return render(request, "deadlines/upcoming.html", context)


@require_GET
def past_deadlines(request):
    past = services.list_past(request.user)
    page = Paginator(past, DEADLINES_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "deadlines/past.html", {"page": page})
