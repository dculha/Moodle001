from django import forms

from courses.forms import MARKDOWN_HELP
from identity.forms import BootstrapMixin


class AnnouncementForm(BootstrapMixin, forms.Form):
    title = forms.CharField(max_length=200)
    text = forms.CharField(
        max_length=20_000, widget=forms.Textarea(attrs={"rows": 10}), help_text=MARKDOWN_HELP
    )
