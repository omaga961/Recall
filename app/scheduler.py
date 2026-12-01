"""The SM-2 spaced-repetition scheduler (spec §10).

A pure function: a card's state and a grade go in, the new state and due date come out.
No database, no clock, no randomness — `today` is passed in by the caller. That is what makes
it testable in isolation, and it is why this module imports nothing from the rest of the app.

Arithmetic is done in Decimal, not float: binary floats cannot represent values like 2.6 or
0.08 exactly (6 * 2.6 == 15.600000000000001), and SM-2's results depend on rounding at .5.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum

MIN_EASE = Decimal("1.30")
MAX_INTERVAL_DAYS = 365
FIRST_INTERVAL_DAYS = 1  # after the 1st successful review in a row
SECOND_INTERVAL_DAYS = 6  # after the 2nd

# Any fixed date works for preview(): intervals do not depend on the date, only due dates do.
_PREVIEW_DAY = date(2000, 1, 1)


class Grade(Enum):
    """The four buttons, valued as SM-2 quality scores q (0–5 scale; we use 2–5)."""

    AGAIN = 2
    HARD = 3
    GOOD = 4
    EASY = 5

    @classmethod
    def from_name(cls, name: str) -> Grade:
        """'again' | 'hard' | 'good' | 'easy' → Grade. Exact lower-case names only."""
        grade = _GRADES_BY_NAME.get(name)
        if grade is None:
            raise ValueError(f"unknown grade {name!r}")
        return grade


_GRADES_BY_NAME = {g.name.lower(): g for g in Grade}


@dataclass(frozen=True)
class CardState:
    """The scheduling numbers of one card. Frozen, so schedule() cannot mutate its input."""

    ease: float  # interval multiplier; starts at 2.50, never below 1.30
    interval_days: int  # days until the next review
    repetitions: int  # successful reviews in a row; back to 0 on Again
    lapses: int  # times forgotten after having been learned


def round_half_up(value: float | int | Decimal, places: int = 0) -> Decimal:
    """Round like at school: .5 always goes up (2.5 → 3), unlike Python's round(2.5) == 2.

    Floats go through str() first so we round the number as written (2.675), not its binary
    approximation (2.67499999…).
    """
    exact = value if isinstance(value, Decimal) else Decimal(str(value))
    # scaleb(-places) builds the quantum: places=0 → 1, places=2 → 0.01.
    return exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _next_ease(ease: Decimal, grade: Grade) -> Decimal:
    # SM-2: EF' = EF + (0.1 − (5 − q) × (0.08 + (5 − q) × 0.02))
    # Per grade: Easy +0.10, Good ±0.00, Hard −0.14, Again −0.32.
    distance = 5 - grade.value
    delta = Decimal("0.1") - distance * (Decimal("0.08") + distance * Decimal("0.02"))
    return max(MIN_EASE, round_half_up(ease + delta, 2))


def schedule(state: CardState, grade: Grade, today: date) -> tuple[CardState, date]:
    """Return the card's new state and its new due date. Pure: no I/O, no clock."""
    # Decimal(str(...)) keeps 2.28 as exactly 2.28 rather than its float approximation.
    ease = _next_ease(Decimal(str(state.ease)), grade)

    if grade is Grade.AGAIN:
        repetitions = 0
        interval = FIRST_INTERVAL_DAYS
        # Forgetting a card you never knew is not a lapse; only a learned card can lapse.
        lapses = state.lapses + (1 if state.repetitions > 0 else 0)
    else:
        repetitions = state.repetitions + 1
        lapses = state.lapses
        if repetitions == 1:
            interval = FIRST_INTERVAL_DAYS
        elif repetitions == 2:
            interval = SECOND_INTERVAL_DAYS
        else:
            # Spec decision: multiply by the NEW ease (the original paper is ambiguous).
            # max(1, …) guards against a 0-day interval from an inconsistent stored state.
            interval = max(1, int(round_half_up(Decimal(state.interval_days) * ease)))

    interval = min(interval, MAX_INTERVAL_DAYS)
    new_state = CardState(
        ease=float(ease), interval_days=interval, repetitions=repetitions, lapses=lapses
    )
    return new_state, today + timedelta(days=interval)


def preview(state: CardState) -> dict[str, int]:
    """Interval in days for each of the four grades, without changing anything.

    It calls schedule() itself, so the numbers on the buttons can never disagree with what
    pressing them actually does (and the browser never needs its own copy of the algorithm).
    """
    return {g.name.lower(): schedule(state, g, _PREVIEW_DAY)[0].interval_days for g in Grade}
