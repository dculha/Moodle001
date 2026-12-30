from django import forms

from identity.forms import BootstrapMixin, EditMixin

from .rules import MAX_CATEGORIES


class PointsField(forms.DecimalField):
    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def to_python(self, value):
        """Accept a decimal comma. With at most two decimals allowed, a thousands
        separator such as 1,000 is refused instead of being misread."""
        return super().to_python(value.replace(",", ".") if isinstance(value, str) else value)


class GradeForm(EditMixin, BootstrapMixin, forms.Form):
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


class WeightsForm(forms.Form):
    """A row for each present category, then a few empty ones for new ones."""

    SPARE_ROWS = 3

    def __init__(self, *args, categories, is_archived, **kwargs):
        super().__init__(*args, **kwargs)
        self.row_names = []
        for index in range(MAX_CATEGORIES):
            names = f"name_{index}", f"weight_{index}"
            self.row_names.append(names)
            number = index + 1
            self.fields[names[0]] = forms.CharField(
                label=f"Name of category {number}", max_length=50, required=False,
                widget=forms.TextInput(attrs={"class": "form-control"}),
            )
            self.fields[names[1]] = forms.IntegerField(
                label=f"Weight of category {number} (%)", min_value=1, max_value=100,
                required=False, widget=forms.NumberInput(attrs={"class": "form-control"}),
            )
            if index < len(categories):
                self.initial[names[0]] = categories[index].name
                self.initial[names[1]] = categories[index].weight
        self.shown = len(categories) + (0 if is_archived else self.SPARE_ROWS)
        for field in self.fields.values():
            field.disabled = is_archived

    def rows(self):
        """The fields of the rows to show."""
        for index, (name, weight) in enumerate(self.row_names):
            row = self[name], self[weight]
            if index < self.shown or any(field.value() for field in row):
                yield row

    def clean(self):
        data = super().clean()
        for name, weight in self.row_names:
            if self.has_error(name) or self.has_error(weight):
                continue
            if data[name] and data[weight] is None:
                self.add_error(weight, "Enter a weight, or clear the name too.")
            elif data[weight] is not None and not data[name]:
                self.add_error(name, "Enter a name, or clear the weight too.")
        return data

    def get_rows(self):
        """As the service takes them."""
        data = self.cleaned_data
        return [
            (data[name], data[weight]) if data[name] else None
            for name, weight in self.row_names
        ]


class ItemCategoriesForm(forms.Form):
    """A choice of category for each assignment and quiz."""

    def __init__(self, *args, categories, columns, is_archived, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [("", "No category (does not count)"), *((c.pk, c.name) for c in categories)]
        for column in columns:
            hidden = "" if column.is_visible else " (hidden from students)"
            self.fields[f"item_{column.item.pk}"] = forms.TypedChoiceField(
                label=f"{column.item.title}{hidden}",
                choices=choices,
                coerce=int,
                empty_value=None,
                required=False,
                disabled=is_archived,
                initial=column.category.pk if column.category else "",
                widget=forms.Select(attrs={"class": "form-select"}),
            )

    def get_choices(self):
        return {
            int(name.removeprefix("item_")): value for name, value in self.cleaned_data.items()
        }
