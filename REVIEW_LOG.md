# Review log

Every AI-written change or AI review: what was kept or rejected, and why (spec §22).

## P1 · SM-2 scheduler (`app/scheduler.py`, `tests/test_scheduler.py`)
- **Author:** Claude (spec §22 overridden; see DECISIONS.md D1).
- **Process:** tests committed first and seen failing (`ImportError`), then the implementation, which passed all 47 scheduler tests on the first run.
- **Verification beyond green tests:** three planted bugs from the §25 list were each caught by the suite: ease floor 1.03 (2 failures), interval multiplied by the old ease (2 failures), banker's rounding instead of half-up (2 failures). Line coverage of `scheduler.py` is 100%.
- **Kept:** Decimal arithmetic internally, with floats only at the `CardState` boundary; `preview()` implemented by calling `schedule()`; strict lower-case `Grade.from_name`.
- **Owner to-do before the defence:** reproduce worked-example row 3 by hand (6 × 2.60 = 15.6 → 16) and row 7 (6 × 2.14 = 12.84 → 13), and explain why `round(2.5) == 2`.

## P2 · Clock, time zones and streaks (`app/clock.py`, `tests/test_clock.py`)
- **Author:** Claude (DECISIONS.md D1).
- **Process:** tests committed first (`c8eb591`, `ModuleNotFoundError`), then the implementation. All 31 clock tests passed on the first run. Coverage of `clock.py` is 100%.
- **Planted-bug check:** ignoring the user's zone (the §25 "datetime.now() without a time zone" bug, 8 failures); dropping the naive-datetime guard (1); forgetting that a streak ending yesterday is still alive (1); capping the streak (3); adding 24 h to the UTC start of day (2, the DST-length tests).
- **Rejected finding:** a planted "start + 1 day" on the *local* midnight survived because it is not actually a bug; aware-datetime arithmetic is wall-clock. The docstring originally implied otherwise and was corrected.
- **Kept:** `valid_timezone` checks membership in `available_timezones()` instead of trying `ZoneInfo(name)`, because Windows' case-insensitive filesystem accepts `asia/beirut`, and path-like names should never reach the filesystem.
- **Deferred:** the "card due on the 19th is in Beirut's queue and not LA's" check is covered here at the date level; the end-to-end SQL version lands in `test_study_api.py` (P8).
- **Owner to-do before the defence:** explain why a review at 00:30 in Beirut counts toward that local day, and where `local_date` is decided (`user_today`, called by the review route in P8).
