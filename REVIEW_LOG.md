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

## P3 · Migrations, connection pool, test database, CI
- **Author:** Claude (DECISIONS.md D1).
- **Checks:** dev database migrated (4 files), then rerun → "nothing to apply". `/healthz` was checked against the real pool: 200, then 503 with the database container stopped, then 200 again after restart. The suite has 106 tests.
- **Design kept:**
  - The runner connects with `autocommit=True`, so every `conn.transaction()` is a real BEGIN…COMMIT per file. With the default (non-autocommit) mode, each file would be a savepoint inside one outer transaction, and one failure would also undo files that had succeeded earlier in the same run.
  - In tests, the `conn` fixture runs `SELECT 1` first so the outer transaction is already open. App code's `conn.transaction()` then becomes a savepoint and can never commit test data.
- **Caught during review:** an f-string building a table name in `test_schema.py`. The spec's rule "no SQL built from strings anywhere" includes tests, so it now uses `psycopg.sql.Identifier`.
- **Open item for P11:** the AI quota reservation commits in the middle of a request. The test fixture will need to keep that inside the rollback (a savepoint-based override) when that phase lands.
- **Deferred to P8:** EXPLAIN on the queue query before and after `0004`. It needs realistic data to mean anything.

## P4 · App shell: middleware, errors, templates, CSS
- **Author:** Claude (agent level 4 for CSS and templates is allowed by §22 anyway).
- **Kept:**
  - A strict CSP (`script-src 'self'`, no inline scripts or styles), enforced by a test that greps pages for inline `<script>`, `style=` and `onclick`.
  - HSTS only in production.
  - 500s are handled inside `RequestContextMiddleware`, so the crash page still passes through the security-headers middleware and is logged with the request id.
  - Logs contain the path only, never the query string, so search terms don't reach the logs.
- **Caught during review:** `logging.basicConfig(force=True)` would have replaced pytest's log-capture handler, so it was removed.
- **Deferred:** `Cache-Control: no-store` on logged-in pages depends on sessions, so it lands in P5 with auth.
