from django import forms

from identity.forms import BootstrapMixin


class PointsField(forms.DecimalField):
    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def to_python(self, value):
        """Accept a decimal comma. With at most two decimals allowed, a thousands
        separator such as 1,000 is refused instead of being misread."""
        return super().to_python(value.replace(",", ".") if isinstance(value, str) else value)


class GradeForm(BootstrapMixin, forms.Form):
    points = PointsField(max_digits=6, decimal_places=2)
    feedback = forms.CharField(
        required=False,
        max_length=20_000,
        widget=forms.Textarea(attrs={"rows": 6}),
        help_text="Optional. The student sees it once the grade is released.",
    )

    def __init__(self, *args, max_points, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["points"].help_text = f"0 to {max_points}, with up to two decimals."
