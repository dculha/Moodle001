from django import forms
from django.conf import settings

from courses.forms import ItemForm
from files.rules import MAX_SIZE
from identity.forms import BootstrapMixin


class AssignmentForm(ItemForm):
    field_order = [
        "title",
        "instructions",
        "due_at",
        "max_points",
        "accepts_late",
        "section",
        "is_visible",
    ]
    instructions = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 10}),
        help_text="Markdown: # Heading, **bold**, - list item, [link text](https://example.com)",
    )
    due_at = forms.DateTimeField(
        label="Due date and time",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        help_text=f"Time zone: {settings.TIME_ZONE}",
    )
    max_points = forms.IntegerField(label="Maximum grade", min_value=1, max_value=1000)
    accepts_late = forms.BooleanField(
        label="Accept late work",
        required=False,
        help_text="Work handed in after the due date is marked as late.",
    )


class SubmissionForm(BootstrapMixin, forms.Form):
    text = forms.CharField(
        required=False, max_length=100_000, widget=forms.Textarea(attrs={"rows": 10})
    )
    file = forms.FileField(required=False, max_length=255, widget=forms.FileInput)
    remove_file = forms.BooleanField(label="Remove the current file", required=False)

    def __init__(self, *args, current_file=None, **kwargs):
        super().__init__(*args, **kwargs)
        help_text = f"Up to {MAX_SIZE // 1024 // 1024} MB. Put several files in a ZIP file."
        if current_file:
            help_text += f" Leave empty to keep {current_file.original_name}."
        else:
            del self.fields["remove_file"]
        self.fields["file"].help_text = help_text
