"""Time, "today" and streaks (spec §11).

The three rules:
1. Store moments in UTC: every timestamp is timezone-aware; naive datetimes are rejected.
2. "Today" is per user: it depends on the user's IANA zone, so it is always computed by
   user_today(), never by date.today() (which would use the server's zone).
3. The clock is injectable: get_now() is the only function that reads the real clock. Routes
   receive it as a FastAPI dependency (Depends(get_now)), so tests can replace it and pretend
   it is 23:59 in Los Angeles. This module itself never imports FastAPI.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo, available_timezones


def get_now() -> datetime:
    """The current moment, timezone-aware, in UTC. The only place the app reads the clock."""
    return datetime.now(UTC)


def user_today(tz_name: str, now: datetime) -> date:
    """The calendar date it is for a user in `tz_name` at the moment `now`.

    At 2026-11-18 23:30 UTC it is already the 19th in Beirut but still the 18th in Los Angeles.
    """
    # utcoffset() is None for naive datetimes. Converting one would silently assume the
    # server's local zone, which is exactly the bug this module exists to prevent.
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("user_today() needs a timezone-aware datetime")
    return now.astimezone(ZoneInfo(tz_name)).date()


def local_day_bounds_utc(tz_name: str, day: date) -> tuple[datetime, datetime]:
    """The UTC moments [start, end) of `day` as lived in `tz_name`.

    Usually 24 hours apart, but 23 on a spring-forward day and 25 on a fall-back day. We build
    both midnights in the local zone and convert each one to UTC. Adding timedelta(days=1) to
    the UTC start instead would be off by an hour on those days, because in UTC a day is
    always exactly 24 hours.
    """
    zone = ZoneInfo(tz_name)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def compute_streak(review_dates: Iterable[date], today: date) -> int:
    """Consecutive local days with at least one review, ending today or yesterday.

    A streak that ends yesterday is still alive: today isn't over yet. Input order and
    duplicates don't matter, and dates after `today` are ignored.
    """
    reviewed = set(review_dates)
    yesterday = today - timedelta(days=1)
    if today in reviewed:
        day = today
    elif yesterday in reviewed:
        day = yesterday
    else:
        return 0

    streak = 0
    while day in reviewed:
        streak += 1
        day -= timedelta(days=1)
    return streak


@cache
def _known_timezones() -> frozenset[str]:
    # Read from the tz database once per process; it never changes while the app runs.
    return frozenset(available_timezones())


@cache
def timezone_choices() -> tuple[str, ...]:
    """Every valid zone name, sorted, for the time-zone dropdowns."""
    return tuple(sorted(_known_timezones()))


def valid_timezone(name: str) -> bool:
    """True only for exact IANA names such as 'Asia/Beirut'.

    Checking membership in the official list, rather than trying ZoneInfo(name), matters:
    on a case-insensitive filesystem (Windows), ZoneInfo('asia/beirut') can succeed, and odd
    names like '../x' must never reach the filesystem at all.
    """
    return name in _known_timezones()
