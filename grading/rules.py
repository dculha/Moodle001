"""Domain rules, testable without a database."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import floor

from django.core.exceptions import ValidationError


MAX_CATEGORIES = 10


def _round_percentage(share):
    """Exact until here, so that a half always rounds up."""
    return Decimal(floor(share * 1000 + Fraction(1, 2))).scaleb(-1)


@dataclass(frozen=True)
class Total:
    points: Decimal | int  # whole numbers if only quizzes count
    max_points: int

    @property
    def share(self):
        return Fraction(self.points) / self.max_points

    @property
    def percentage(self):
        return _round_percentage(self.share)


@dataclass(frozen=True)
class WeightedTotal:
    """Has no points, because they do not add up to it."""

    share: Fraction

    @property
    def percentage(self):
        return _round_percentage(self.share)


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


def calculate_weighted_total(parts):
    """`parts` holds the weight and the total of each category. Those without a
    total are left out, and the other weights count for more."""
    parts = [(weight, total) for weight, total in parts if total is not None]
    if not parts:
        return None
    weights = sum(weight for weight, _ in parts)
    return WeightedTotal(sum(weight * total.share for weight, total in parts) / weights)


def check_weights(categories):
    """`categories` holds names and weights. None at all means no weighting."""
    if len(categories) > MAX_CATEGORIES:
        raise ValidationError(f"A course can have at most {MAX_CATEGORIES} categories.")
    if len({name.casefold() for name, _ in categories}) < len(categories):
        raise ValidationError("Two categories have the same name.")
    if any(not 1 <= weight <= 100 for _, weight in categories):
        raise ValidationError("Weights are between 1% and 100%.")
    total = sum(weight for _, weight in categories)
    if categories and total != 100:
        raise ValidationError(f"The weights add up to {total}%. They must add up to 100%.")
