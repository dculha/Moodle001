from django.db import models

from courses.models import CourseItem, Enrolment

from .rules import MAX_ATTEMPTS, MULTIPLE_CHOICE, SHORT_ANSWER, TRUE_FALSE


class Quiz(models.Model):
    """The details of a quiz-type CourseItem, which holds the title, position
    and visibility."""

    item = models.OneToOneField(CourseItem, on_delete=models.CASCADE, related_name="quiz")
    instructions = models.TextField(blank=True, help_text="Markdown.")
    due_at = models.DateTimeField()
    max_attempts = models.PositiveSmallIntegerField(default=1)

    class Meta:
        verbose_name_plural = "quizzes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_attempts__gte=1, max_attempts__lte=MAX_ATTEMPTS),
                name="quiz_max_attempts_in_range",
            ),
        ]

    def __str__(self):
        return self.item.title


class QuestionType(models.TextChoices):
    MULTIPLE_CHOICE = MULTIPLE_CHOICE, "Multiple choice"
    TRUE_FALSE = TRUE_FALSE, "True/false"
    SHORT_ANSWER = SHORT_ANSWER, "Short answer"


class Question(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    type = models.CharField(max_length=10, choices=QuestionType)
    text = models.TextField(help_text="Markdown.")
    points = models.PositiveSmallIntegerField()
    position = models.PositiveIntegerField()

    class Meta:
        constraints = [
            # Checked at commit, so two questions can swap places.
            models.UniqueConstraint(
                fields=["quiz", "position"],
                name="question_position_unique",
                deferrable=models.Deferrable.DEFERRED,
            ),
            models.CheckConstraint(
                condition=models.Q(points__gte=1), name="question_points_positive"
            ),
        ]

    def __str__(self):
        return f"Question {self.position} of {self.quiz}"


class Option(models.Model):
    """A choice, or for a short answer question an accepted answer. Never send
    `is_correct` or accepted answers to a student."""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    text = models.CharField(max_length=200)
    is_correct = models.BooleanField()
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["question", "position"], name="option_position_unique"
            ),
        ]

    def __str__(self):
        return self.text


class Attempt(models.Model):
    """One handed-in quiz. PROTECT keeps a quiz with attempts from being deleted."""

    quiz = models.ForeignKey(Quiz, on_delete=models.PROTECT, related_name="attempts")
    enrolment = models.ForeignKey(
        Enrolment, on_delete=models.PROTECT, related_name="quiz_attempts"
    )
    submitted_at = models.DateTimeField()
    # Worked out from the answers, and again whenever a question is corrected.
    points = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.enrolment.user} for {self.quiz}"


class Answer(models.Model):
    """An answer to one question: an option, or text for a short answer question.
    Unanswered questions have none."""

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name="answers")
    option = models.ForeignKey(Option, on_delete=models.PROTECT, null=True, blank=True)
    text = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "question"], name="one_answer_per_question"
            ),
            models.CheckConstraint(
                condition=models.Q(option__isnull=False, text="")
                | (models.Q(option__isnull=True) & ~models.Q(text="")),
                name="answer_is_option_or_text",
            ),
        ]

    def __str__(self):
        return self.text or str(self.option)
