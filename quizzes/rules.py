"""Domain rules, testable without a database."""

import unicodedata

from django.core.exceptions import ValidationError

MULTIPLE_CHOICE, TRUE_FALSE, SHORT_ANSWER = "choice", "true-false", "short"
MAX_ATTEMPTS = 10
MAX_POINTS = 100
MIN_CHOICES, MAX_CHOICES = 2, 10
MAX_ACCEPTED = 20
# Turkish has two letters i, and computers disagree on their capitals.
SAME_LETTER = str.maketrans("Iİı", "iii")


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


def check_can_attempt(*, now, due_at, used, max_attempts, question_count):
    if question_count == 0:
        raise ValidationError("This quiz has no questions yet.")
    if now > due_at:
        raise ValidationError("The due date has passed, so this quiz can no longer be taken.")
    if used >= max_attempts:
        raise ValidationError("You have used all your attempts.")


def normalise(text):
    """What counts as the same short answer."""
    text = unicodedata.normalize("NFC", text).translate(SAME_LETTER)
    # Lower-casing İ can leave its dot behind as a separate, invisible character.
    text = text.replace("i\u0307", "i")
    return " ".join(text.split()).casefold()


def is_accepted(given, accepted):
    return normalise(given) in {normalise(text) for text in accepted}


def get_result(
    best, *, max_points, due_at, now, is_archived=False, archived_at=None, joined_at=None
):
    """The points that a quiz adds to the gradebook, or None if it does not count.
    `best` is the best attempt, or None without any. A quiz that was not taken
    counts as 0 after the due date, unless archiving the course closed it earlier or the student
    joined later."""
    if max_points == 0:
        return None
    if best is not None:
        return best
    if is_archived and (archived_at is None or archived_at < due_at):
        return None
    if joined_at is not None and joined_at > due_at:
        return None
    return 0 if now > due_at else None


def reopens_with_known_answers(*, now, old_due_at, new_due_at, has_attempts):
    """Whether a new due date lets students try again after they could see the
    correct answers."""
    return (
        has_attempts
        and can_see_answers(now=now, due_at=old_due_at)
        and not can_see_answers(now=now, due_at=new_due_at)
    )


def can_see_answers(*, now, due_at):
    """Whether students see which answers are correct."""
    return now > due_at
