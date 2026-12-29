from django import forms
from django.core.exceptions import ValidationError

from courses.forms import MARKDOWN_HELP, DueDateField, ItemForm
from identity.forms import BootstrapMixin

from .models import Option, QuestionType
from .rules import MAX_ATTEMPTS, MAX_CHOICES, MAX_POINTS, MIN_CHOICES, check_options

OPTION_LENGTH = Option._meta.get_field("text").max_length


class QuizForm(ItemForm):
    field_order = [
        "title",
        "instructions",
        "due_at",
        "max_attempts",
        "section",
        "is_visible",
    ]
    instructions = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 5}), help_text=MARKDOWN_HELP
    )
    due_at = DueDateField()
    max_attempts = forms.IntegerField(
        label="Attempts allowed",
        min_value=1,
        max_value=MAX_ATTEMPTS,
        help_text=f"1 to {MAX_ATTEMPTS}. The best attempt counts.",
    )


class QuestionForm(BootstrapMixin, forms.Form):
    """Each type of question adds fields for its answers, and turns them into
    `options`: the text of each option and whether it is correct.

    Pass `fixed_options`, their number, once students have taken the quiz. Then
    the points and the number of choices can no longer be changed."""

    type = None
    text = forms.CharField(
        label="Question",
        max_length=10_000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=MARKDOWN_HELP,
    )
    points = forms.IntegerField(min_value=1, max_value=MAX_POINTS)

    def __init__(self, *args, fixed_options=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["points"].disabled = fixed_options is not None

    @classmethod
    def get_initial(cls, question):
        return {
            "text": question.text,
            "points": question.points,
            **cls.get_answers(list(question.options.all())),
        }

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        options = self.get_options(data)
        check_options(self.type, options)
        return {"text": data["text"], "points": data["points"], "options": options}


class MultipleChoiceForm(QuestionForm):
    type = QuestionType.MULTIPLE_CHOICE

    def __init__(self, *args, fixed_options=None, **kwargs):
        super().__init__(*args, fixed_options=fixed_options, **kwargs)
        self.numbers = numbers = range(1, (fixed_options or MAX_CHOICES) + 1)
        required = fixed_options or MIN_CHOICES
        for number in numbers:
            self.fields[f"option_{number}"] = forms.CharField(
                label=f"Option {number}" + (" (optional)" if number > required else ""),
                max_length=OPTION_LENGTH,
                required=number <= required,
                widget=forms.TextInput(attrs={"class": "form-control"}),
            )
        self.fields["correct"] = forms.TypedChoiceField(
            label="Correct option",
            coerce=int,
            choices=[("", "Choose"), *((number, f"Option {number}") for number in numbers)],
            widget=forms.Select(attrs={"class": "form-select"}),
        )
        self.order_fields(["text", *(f"option_{number}" for number in numbers), "correct"])

    @staticmethod
    def get_answers(options):
        answers = {f"option_{number}": option.text for number, option in enumerate(options, 1)}
        correct = [number for number, option in enumerate(options, 1) if option.is_correct]
        return answers | {"correct": correct[0]}

    def get_options(self, data):
        if not data[f"option_{data['correct']}"]:
            raise ValidationError(
                {"correct": "This option is empty. Choose one that you filled in."}
            )
        return [
            (data[f"option_{number}"], number == data["correct"])
            for number in self.numbers
            if data[f"option_{number}"]
        ]


class TrueFalseForm(QuestionForm):
    type = QuestionType.TRUE_FALSE
    field_order = ["text", "correct", "points"]
    correct = forms.ChoiceField(
        label="Correct answer", choices=[("", "Choose"), ("True", "True"), ("False", "False")]
    )

    @staticmethod
    def get_answers(options):
        return {"correct": next(option.text for option in options if option.is_correct)}

    def get_options(self, data):
        return [(text, text == data["correct"]) for text in ("True", "False")]


class ShortAnswerForm(QuestionForm):
    type = QuestionType.SHORT_ANSWER
    field_order = ["text", "accepted", "points"]
    accepted = forms.CharField(
        label="Accepted answers",
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="One on each line. Capitals and extra spaces do not matter.",
    )

    @staticmethod
    def get_answers(options):
        return {"accepted": "\n".join(option.text for option in options)}

    def clean_accepted(self):
        lines = [" ".join(line.split()) for line in self.cleaned_data["accepted"].splitlines()]
        answers = list(dict.fromkeys(line for line in lines if line))
        if any(len(answer) > OPTION_LENGTH for answer in answers):
            raise ValidationError(f"An answer can have at most {OPTION_LENGTH} characters.")
        return answers

    def get_options(self, data):
        return [(answer, True) for answer in data["accepted"]]


QUESTION_FORMS = {
    form.type: form for form in (MultipleChoiceForm, TrueFalseForm, ShortAnswerForm)
}
