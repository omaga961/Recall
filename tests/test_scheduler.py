"""Tests for the SM-2 scheduler (spec §10), written before the implementation.

The scheduler is a pure function, so every test is just: state in → state out.
"""

import ast
import dataclasses
import random
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.scheduler import CardState, Grade, preview, round_half_up, schedule

NEW = CardState(ease=2.5, interval_days=0, repetitions=0, lapses=0)
TODAY = date(2026, 12, 1)


def run(grades: list[Grade], start: CardState = NEW, today: date = TODAY):
    """Apply grades in order; return the final state and due date."""
    state, due = start, None
    for grade in grades:
        state, due = schedule(state, grade, today)
    return state, due


# --- round_half_up: the "Python's round() is not school rounding" trap ----------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (2.5, 3),  # round(2.5) == 2 (banker's rounding); school rounding gives 3
        (3.5, 4),
        (15.6, 16),
        (6 * 2.6, 16),  # 15.600000000000001 in float
        (12.84, 13),
        (0.5, 1),
    ],
)
def test_round_half_up_to_integer(value, expected):
    assert round_half_up(value) == expected


def test_round_half_up_to_two_places_avoids_float_error():
    # As a float, 2.675 is stored as 2.67499999..., so round(2.675, 2) gives 2.67.
    assert round_half_up(2.675, 2) == Decimal("2.68")


# --- The worked example (spec §10): one card, seven reviews, every row a test --------------

WORKED_EXAMPLE = [
    # grade,       ease,  reps, interval, lapses
    (Grade.GOOD, 2.50, 1, 1, 0),
    (Grade.GOOD, 2.50, 2, 6, 0),
    (Grade.EASY, 2.60, 3, 16, 0),
    (Grade.AGAIN, 2.28, 0, 1, 1),
    (Grade.GOOD, 2.28, 1, 1, 1),
    (Grade.HARD, 2.14, 2, 6, 1),
    (Grade.GOOD, 2.14, 3, 13, 1),
]


@pytest.mark.parametrize("row", range(len(WORKED_EXAMPLE)), ids=lambda r: f"row{r + 1}")
def test_worked_example_row(row):
    grades = [g for g, *_ in WORKED_EXAMPLE[: row + 1]]
    _, ease, reps, interval, lapses = WORKED_EXAMPLE[row]

    state, due = run(grades)

    assert state == CardState(ease=ease, interval_days=interval, repetitions=reps, lapses=lapses)
    assert due == date(2026, 12, 1 + interval)


@pytest.mark.parametrize(
    ("grade", "ease_after"),
    [(Grade.EASY, 2.60), (Grade.GOOD, 2.50), (Grade.HARD, 2.36), (Grade.AGAIN, 2.18)],
)
def test_ease_change_per_grade(grade, ease_after):
    # Easy +0.10 · Good ±0.00 · Hard −0.14 · Again −0.32
    state, _ = schedule(NEW, grade, TODAY)
    assert state.ease == ease_after


# --- Bounds ----------------------------------------------------------------------------------


def test_ease_never_drops_below_floor():
    state, _ = run([Grade.AGAIN] * 10)
    assert state.ease == 1.30


def test_interval_never_exceeds_365_days():
    state, due = run([Grade.EASY] * 20)
    assert state.interval_days == 365
    assert due == date(2027, 12, 1)


# --- Lapses ----------------------------------------------------------------------------------


def test_again_on_a_new_card_does_not_count_as_lapse():
    state, due = schedule(NEW, Grade.AGAIN, TODAY)
    assert state == CardState(ease=2.18, interval_days=1, repetitions=0, lapses=0)
    assert due == date(2026, 12, 2)


def test_again_on_a_learned_card_counts_as_lapse():
    learned, _ = run([Grade.GOOD, Grade.GOOD])
    state, _ = schedule(learned, Grade.AGAIN, TODAY)
    assert (state.repetitions, state.interval_days, state.lapses) == (0, 1, 1)


def test_hard_on_a_new_card_is_still_a_success():
    state, _ = schedule(NEW, Grade.HARD, TODAY)
    assert (state.repetitions, state.interval_days) == (1, 1)


# --- preview() --------------------------------------------------------------------------------


SAMPLE_STATES = [
    NEW,
    CardState(ease=2.5, interval_days=1, repetitions=1, lapses=0),
    CardState(ease=2.6, interval_days=6, repetitions=2, lapses=0),
    CardState(ease=1.3, interval_days=200, repetitions=7, lapses=3),
    CardState(ease=3.1, interval_days=365, repetitions=9, lapses=0),
]


@pytest.mark.parametrize("state", SAMPLE_STATES)
def test_preview_matches_what_schedule_produces(state):
    expected = {g.name.lower(): schedule(state, g, TODAY)[0].interval_days for g in Grade}
    assert preview(state) == expected


def test_preview_of_a_new_card():
    assert preview(NEW) == {"again": 1, "hard": 1, "good": 1, "easy": 1}


def test_preview_of_a_mature_card():
    state = CardState(ease=2.5, interval_days=6, repetitions=2, lapses=0)
    # hard: 6×2.36=14.16→14 · good: 6×2.5=15 · easy: 6×2.6=15.6→16
    assert preview(state) == {"again": 1, "hard": 14, "good": 15, "easy": 16}


# --- Purity -----------------------------------------------------------------------------------


def test_schedule_does_not_change_its_input():
    before = CardState(ease=2.5, interval_days=6, repetitions=2, lapses=0)
    snapshot = dataclasses.replace(before)
    schedule(before, Grade.AGAIN, TODAY)
    assert before == snapshot


def test_card_state_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        NEW.ease = 9.9  # type: ignore[misc]


def test_schedule_is_deterministic():
    assert schedule(NEW, Grade.GOOD, TODAY) == schedule(NEW, Grade.GOOD, TODAY)


# --- Calendar edges --------------------------------------------------------------------------


def test_due_date_crosses_month_end():
    _, due = schedule(NEW, Grade.GOOD, date(2027, 1, 31))
    assert due == date(2027, 2, 1)


def test_due_date_lands_on_leap_day():
    _, due = schedule(NEW, Grade.GOOD, date(2028, 2, 28))
    assert due == date(2028, 2, 29)


# --- Grade parsing -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "grade"),
    [("again", Grade.AGAIN), ("hard", Grade.HARD), ("good", Grade.GOOD), ("easy", Grade.EASY)],
)
def test_grade_from_name(name, grade):
    assert Grade.from_name(name) is grade


@pytest.mark.parametrize("bad", ["", "GOOD ", "great", "4", "__class__"])
def test_grade_from_name_rejects_unknown(bad):
    with pytest.raises(ValueError):
        Grade.from_name(bad)


def test_sm2_quality_values():
    assert [g.value for g in Grade] == [2, 3, 4, 5]


# --- Architecture: the scheduler stays framework-free ---------------------------------------


def test_scheduler_imports_only_the_standard_library():
    source = Path(__file__).parent.parent / "app" / "scheduler.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= sys.stdlib_module_names, imported - sys.stdlib_module_names


# --- Property test: invariants hold for any sequence of grades -------------------------------


def test_invariants_hold_for_random_grade_sequences():
    rng = random.Random(1234)  # fixed seed: the same 1,000 sequences on every run
    grades = list(Grade)
    for _ in range(1000):
        sequence = [rng.choice(grades) for _ in range(rng.randint(1, 40))]
        state = NEW
        for grade in sequence:
            state, due = schedule(state, grade, TODAY)
            assert state.ease >= 1.30
            assert 1 <= state.interval_days <= 365
            assert state.repetitions >= 0
            assert 0 <= state.lapses <= sequence.count(Grade.AGAIN)
            assert due == date.fromordinal(TODAY.toordinal() + state.interval_days)
            assert round(state.ease, 2) == state.ease  # always exactly two decimal places
