from django import forms

from identity.forms import BootstrapMixin


class SettingsForm(BootstrapMixin, forms.Form):
    grades = forms.BooleanField(label="My grades are released", required=False)
    announcements = forms.BooleanField(
        label="Someone posts an announcement in one of my courses", required=False
    )
