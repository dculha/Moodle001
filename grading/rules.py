"""Domain rules, testable without a database."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError


@dataclass(frozen=True)
class Total:
    points: Decimal | int  # whole numbers if only quizzes count
    max_points: int

    @property
    def percentage(self):
        exact = Decimal(self.points) * 100 / self.max_points
        return exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def check_points(points, max_points):
    if not 0 <= points <= max_points:
        raise ValidationError({"points": f"Enter points between 0 and {max_points}."})


def calculate_total(results):
    """`results` holds the points and the maximum of each grade that counts.
    Without any, there is no total, rather than a total of zero."""
    results = list(results)
    if not results:
        return None
    return Total(sum(points for points, _ in results), sum(maximum for _, maximum in results))
