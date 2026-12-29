from django import forms

from identity.forms import BootstrapMixin

from .models import Category, Role


class CategoryForm(BootstrapMixin, forms.Form):
    name = forms.CharField(max_length=100)


class NewCourseForm(BootstrapMixin, forms.Form):
    category = forms.ModelChoiceField(Category.objects.order_by("name"))
    code = forms.CharField(max_length=30, help_text="Unique, for example CS101.")
    title = forms.CharField(max_length=200)
    description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}))


class TeacherCourseForm(BootstrapMixin, forms.Form):
    description = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}))
    is_visible = forms.BooleanField(label="Visible to students", required=False)


class AdminCourseForm(NewCourseForm):
    is_visible = forms.BooleanField(label="Visible to students", required=False)


class EnrolStudentForm(BootstrapMixin, forms.Form):
    email = forms.EmailField(
        label="Student's email address", help_text="Enter the exact address of their account."
    )


class EnrolForm(EnrolStudentForm):
    role = forms.ChoiceField(choices=Role)
