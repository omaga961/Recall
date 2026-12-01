"""Tests for dates, time zones and streaks (spec §11), written before the implementation."""

import ast
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.clock import compute_streak, get_now, local_day_bounds_utc, user_today, valid_timezone

BEIRUT = "Asia/Beirut"
LOS_ANGELES = "America/Los_Angeles"
PARIS = "Europe/Paris"


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# --- get_now ----------------------------------------------------------------------------------


def test_get_now_is_timezone_aware_utc():
    now = get_now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


# --- user_today: "today" depends on where the user lives ---------------------------------------


def test_same_moment_is_a_different_day_in_beirut_and_los_angeles():
    moment = utc(2026, 11, 18, 23, 30)
    assert user_today(BEIRUT, moment) == date(2026, 11, 19)  # UTC+2 → 01:30 on the 19th
    assert user_today(LOS_ANGELES, moment) == date(2026, 11, 18)  # UTC−8 → 15:30 on the 18th


def test_card_due_on_the_19th_is_due_for_beirut_but_not_los_angeles():
    # The queue rule is `due_on <= user's today`; at this moment only Beirut has reached the 19th.
    moment, due_on = utc(2026, 11, 18, 23, 30), date(2026, 11, 19)
    assert due_on <= user_today(BEIRUT, moment)
    assert not due_on <= user_today(LOS_ANGELES, moment)


def test_review_at_2330_utc_counts_toward_beirut_next_day():
    # reviews.local_date is computed with user_today, which the per-day chart groups by.
    assert user_today(BEIRUT, utc(2026, 11, 18, 23, 30)) == date(2026, 11, 19)


def test_local_midnight_is_the_exact_boundary():
    assert user_today(BEIRUT, utc(2026, 11, 18, 21, 59, 59)) == date(2026, 11, 18)
    assert user_today(BEIRUT, utc(2026, 11, 18, 22, 0, 0)) == date(2026, 11, 19)


def test_now_given_in_another_offset_is_handled():
    plus_five = timezone(timedelta(hours=5))
    moment = datetime(2026, 11, 19, 4, 30, tzinfo=plus_five)  # = 2026-11-18 23:30 UTC
    assert user_today(BEIRUT, moment) == date(2026, 11, 19)
    assert user_today(LOS_ANGELES, moment) == date(2026, 11, 18)


def test_naive_datetime_is_rejected():
    # A naive datetime has no zone, so "today" would silently depend on the server's clock.
    with pytest.raises(ValueError):
        user_today(BEIRUT, datetime(2026, 11, 18, 23, 30))


# --- Daylight saving (Europe/Paris: spring forward 2026-03-29, fall back 2026-10-25) ----------


def test_today_is_correct_around_spring_forward():
    assert user_today(PARIS, utc(2026, 3, 28, 22, 59)) == date(2026, 3, 28)  # 23:59 CET
    assert user_today(PARIS, utc(2026, 3, 28, 23, 0)) == date(2026, 3, 29)  # 00:00 CET
    assert user_today(PARIS, utc(2026, 3, 29, 21, 59)) == date(2026, 3, 29)  # 23:59 CEST
    assert user_today(PARIS, utc(2026, 3, 29, 22, 0)) == date(2026, 3, 30)  # 00:00 CEST


def test_today_is_correct_around_fall_back():
    assert user_today(PARIS, utc(2026, 10, 24, 21, 59)) == date(2026, 10, 24)  # 23:59 CEST
    assert user_today(PARIS, utc(2026, 10, 24, 22, 0)) == date(2026, 10, 25)  # 00:00 CEST
    assert user_today(PARIS, utc(2026, 10, 25, 22, 59)) == date(2026, 10, 25)  # 23:59 CET
    assert user_today(PARIS, utc(2026, 10, 25, 23, 0)) == date(2026, 10, 26)  # 00:00 CET


def test_spring_forward_day_is_23_hours_long():
    start, end = local_day_bounds_utc(PARIS, date(2026, 3, 29))
    assert (start, end) == (utc(2026, 3, 28, 23), utc(2026, 3, 29, 22))
    assert end - start == timedelta(hours=23)


def test_fall_back_day_is_25_hours_long():
    start, end = local_day_bounds_utc(PARIS, date(2026, 10, 25))
    assert (start, end) == (utc(2026, 10, 24, 22), utc(2026, 10, 25, 23))
    assert end - start == timedelta(hours=25)


def test_day_bounds_are_utc_and_contain_the_local_day():
    start, end = local_day_bounds_utc(BEIRUT, date(2026, 11, 19))
    assert start.utcoffset() == timedelta(0)
    assert user_today(BEIRUT, start) == date(2026, 11, 19)
    assert user_today(BEIRUT, end - timedelta(microseconds=1)) == date(2026, 11, 19)
    assert user_today(BEIRUT, end) == date(2026, 11, 20)


# --- Streaks (spec §11 definitions) ------------------------------------------------------------

TODAY = date(2026, 11, 18)


def days_ago(*offsets: int) -> list[date]:
    return [TODAY - timedelta(days=n) for n in offsets]


def test_streak_reviewed_today_and_four_days_before():
    assert compute_streak(days_ago(0, 1, 2, 3, 4), TODAY) == 5


def test_streak_still_alive_when_today_not_reviewed_yet():
    assert compute_streak(days_ago(1, 2, 3, 4, 5), TODAY) == 5


def test_streak_broken_when_last_review_was_two_days_ago():
    assert compute_streak(days_ago(2, 3, 4), TODAY) == 0


def test_streak_is_zero_with_no_reviews():
    assert compute_streak([], TODAY) == 0


def test_streak_stops_at_the_first_gap():
    assert compute_streak(days_ago(0, 1, 3, 4, 5), TODAY) == 2


def test_streak_of_one_for_a_review_today_only():
    assert compute_streak(days_ago(0), TODAY) == 1


def test_streak_ignores_order_and_duplicates():
    assert compute_streak(days_ago(2, 0, 1, 1, 0), TODAY) == 3


def test_streak_ignores_future_dates():
    # Can happen briefly if a user moves to a zone that is behind their old one.
    assert compute_streak([TODAY + timedelta(days=1), *days_ago(0, 1)], TODAY) == 2


def test_streak_across_a_month_boundary():
    first = date(2026, 12, 1)
    dates = [first - timedelta(days=n) for n in range(4)]  # Dec 1, Nov 30, 29, 28
    assert compute_streak(dates, first) == 4


# --- valid_timezone ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["UTC", BEIRUT, LOS_ANGELES, PARIS])
def test_real_timezones_are_valid(name):
    assert valid_timezone(name)


@pytest.mark.parametrize("name", ["", "Mars/Olympus", "../../etc/passwd", "asia/beirut", "UTC+2"])
def test_fake_timezones_are_invalid(name):
    assert not valid_timezone(name)


# --- Architecture: the clock helpers stay framework-free -------------------------------------


def test_clock_imports_only_the_standard_library():
    source = Path(__file__).parent.parent / "app" / "clock.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= sys.stdlib_module_names, imported - sys.stdlib_module_names
