from django.contrib import messages
from django.shortcuts import redirect
from django.views.decorators.http import require_http_methods

from . import services
from .forms import SettingsForm


@require_http_methods(["GET", "POST"])
def notification_settings(request):
    """Saves the form that is on the profile page."""
    if request.method == "POST":
        form = SettingsForm(request.POST)
        if form.is_valid():
            services.save_settings(request.user, **form.cleaned_data)
            messages.success(request, "Your email settings were saved.")
    return redirect("profile")
