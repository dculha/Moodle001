"""Domain rules, testable without a database."""

from django.core.exceptions import ValidationError

MULTIPLE_CHOICE, TRUE_FALSE, SHORT_ANSWER = "choice", "true-false", "short"
MAX_ATTEMPTS = 10
MAX_POINTS = 100
MIN_CHOICES, MAX_CHOICES = 2, 10
MAX_ACCEPTED = 20


def check_options(type, options):
    """`options` holds the text of each option and whether it is correct. For a
    short answer question they are the accepted answers."""
    texts = [text for text, _ in options]
    correct = sum(is_correct for _, is_correct in options)
    if not all(text.strip() for text in texts):
        raise ValidationError("An option cannot be empty.")
    if len(set(texts)) < len(texts):
        raise ValidationError("The same option is listed twice.")
    if type == SHORT_ANSWER:
        if not 1 <= len(options) <= MAX_ACCEPTED:
            raise ValidationError(f"Enter 1 to {MAX_ACCEPTED} accepted answers.")
        if correct != len(options):
            raise ValidationError("Every accepted answer must be correct.")
        return
    if type == TRUE_FALSE and texts != ["True", "False"]:
        raise ValidationError("The options must be True and False.")
    if not MIN_CHOICES <= len(options) <= MAX_CHOICES:
        raise ValidationError(f"Enter {MIN_CHOICES} to {MAX_CHOICES} options.")
    if correct != 1:
        raise ValidationError("Choose exactly one correct option.")
