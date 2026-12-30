from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from audit.models import Action
from files.rules import MAX_SIZE
from identity.editing import EditConflict
from identity.forms import BootstrapMixin, EditMixin

from .models import Category, Course, ItemType, Role, Section
from .rules import is_due_year

MARKDOWN_HELP = (
    "Markdown: # Heading, **bold**, - list item, [link text](https://example.com)"
)
# These concern no course.
ACCOUNT_ACTIONS = {
    Action.ADMIN_GIVEN,
    Action.ADMIN_REMOVED,
    Action.SUSPENDED,
    Action.REACTIVATED,
}


class DueDateField(forms.DateTimeField):
    def __init__(self, **kwargs):
        super().__init__(
            label="Due date and time",
            widget=forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
            help_text=f"Time zone: {settings.TIME_ZONE}",
            **kwargs,
        )

    def validate(self, value):
        super().validate(value)
        if value and not is_due_year(value.year):
            raise ValidationError("Enter a year from 2000 to 2099.")


class CategoryForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=100)


class NewCourseForm(EditMixin, BootstrapMixin, forms.Form):
    category = forms.ModelChoiceField(Category.objects.order_by("name"))
    code = forms.CharField(max_length=30, help_text="Unique, for example CS101.")
    title = forms.CharField(max_length=200)
    description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}))


class CopyCourseForm(NewCourseForm):
    days = forms.IntegerField(
        label="Days to move all due dates",
        min_value=-3650,
        max_value=3650,
        help_text="364 days keeps the same weekdays a year later. Enter 0 to keep the dates, "
        "or a negative number to move them back.",
    )


class TeacherCourseForm(EditMixin, BootstrapMixin, forms.Form):
    description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}))
    is_visible = forms.BooleanField(label="Visible to students", required=False)


class AdminCourseForm(NewCourseForm):
    is_visible = forms.BooleanField(label="Visible to students", required=False)


class EnrolStudentForm(BootstrapMixin, forms.Form):
    email = forms.EmailField(
        label="Student's email address", help_text="Enter the exact address of their account."
    )


class JoinForm(BootstrapMixin, forms.Form):
    code = forms.CharField(
        max_length=50,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters"}),
        help_text="Your teacher gives you this code. It looks like ABCDE-FGH23.",
    )


class ImportForm(BootstrapMixin, forms.Form):
    people = forms.CharField(
        label="People",
        max_length=200_000,
        strip=False,  # keeps the line numbers right
        widget=forms.Textarea(attrs={"rows": 10, "wrap": "off", "spellcheck": "false"}),
        help_text="One person per line: the name, then the email address. You can copy these "
        "two columns from a spreadsheet, without the row of headings.",
    )
    course = forms.ModelChoiceField(
        Course.objects.filter(is_archived=False).order_by("code"),
        label="Enrol them as students in",
        required=False,
        empty_label="No course",
    )


class EnrolForm(EnrolStudentForm):
    role = forms.ChoiceField(choices=Role)


class CourseLogForm(BootstrapMixin, forms.Form):
    person = forms.CharField(label="Name", required=False, max_length=200)
    action = forms.ChoiceField(
        label="Type of change",
        required=False,
        choices=[
            ("", "All"),
            *(choice for choice in Action.choices if choice[0] not in ACCOUNT_ACTIONS),
        ],
    )


class LogForm(BootstrapMixin, forms.Form):
    course = forms.CharField(label="Course code or title", required=False, max_length=200)
    person = forms.CharField(label="Name or email", required=False, max_length=200)
    action = forms.ChoiceField(
        label="Type of change", required=False, choices=[("", "All"), *Action.choices]
    )


class SectionForm(EditMixin, BootstrapMixin, forms.Form):
    title = forms.CharField(max_length=200)
    is_visible = forms.BooleanField(label="Visible to students", required=False)


class ItemForm(SectionForm):
    """Each type of item adds its own `content` field. Pass `sections` when
    editing, to allow a move to another section."""

    field_order = ["title", "content", "section", "is_visible"]
    section = forms.ModelChoiceField(Section.objects.none(), empty_label=None)

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        if sections is None:
            del self.fields["section"]
        else:
            self.fields["section"].queryset = sections


class PageForm(ItemForm):
    content = forms.CharField(
        label="Text",
        widget=forms.Textarea(attrs={"rows": 15}),
        help_text=MARKDOWN_HELP,
    )


class FileForm(ItemForm):
    lost_upload = False
    content = forms.FileField(label="File", max_length=255, widget=forms.FileInput)

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, sections=sections, **kwargs)
        self.fields["content"].help_text = f"Up to {MAX_SIZE // 1024 // 1024} MB."
        if sections is not None:
            self.fields["content"].required = False
            self.fields["content"].help_text += " Leave empty to keep the current file."

    def add_error(self, field, error):
        """After a conflict the user saves again, but browsers forget chosen files."""
        super().add_error(field, error)
        if isinstance(error, EditConflict) and self.files.get("content"):
            self.lost_upload = True
            super().add_error("content", "Choose the file again. It was not saved.")

    def clean(self):
        """Refuse once if the lost file is not chosen again. The next page no longer
        says that one was lost."""
        data = super().clean()
        if "lost_upload" in self.data and not self.files.get("content"):
            self.add_error(
                "content",
                "Your new file was not saved. Choose it again, or save once more to "
                "keep the current file.",
            )
        return data


class LinkForm(ItemForm):
    content = forms.URLField(label="Address", max_length=2000, assume_scheme="https")


class VideoForm(ItemForm):
    content = forms.URLField(
        label="Video address",
        max_length=2000,
        assume_scheme="https",
        help_text="The address of a YouTube or Vimeo video.",
    )


ITEM_FORMS = {
    ItemType.PAGE: PageForm,
    ItemType.FILE: FileForm,
    ItemType.LINK: LinkForm,
    ItemType.VIDEO: VideoForm,
}
