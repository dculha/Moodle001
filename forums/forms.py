from django import forms

from courses.forms import MARKDOWN_HELP
from identity.forms import BootstrapMixin


class PostForm(BootstrapMixin, forms.Form):
    text = forms.CharField(
        max_length=20_000, widget=forms.Textarea(attrs={"rows": 6}), help_text=MARKDOWN_HELP
    )


class DiscussionForm(PostForm):
    title = forms.CharField(max_length=200)
    field_order = ["title", "text"]
