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

## P5 · Accounts, sessions, CSRF, lock-out (F1, §15 rows 1, 5, 6, 7)
- **Author:** Claude (DECISIONS.md D1; §22 rates security at AI level 2–3, so the owner must be able to explain every line).
- **Planted-bug check** (7 bugs): lock-out removed (3 tests fail); CSRF token not compared (3); CSRF check disabled (6); a login message that reveals unknown emails (1); `no-store` removed (1); dummy-hash timing defence removed (initially **survived**); session not cleared on login (initially **survived**).
  - **Fix for the survivors:** a spy test proves unknown emails still run one password verification. For the session, a unit test of `start_user_session` replaced a weak HTTP-level test: fetching the login form already consumes stale flashes, so no HTTP flow could observe the bug. That clear() is defence in depth, and this is now documented in the test.
- **Live check against the real pool:** a test-only connection that rolls back can't prove commits. Running uvicorn against the dev database: register → 303; dashboard → 200 with `no-store`; logout → 303; a fresh-browser login succeeded (so the row was committed); a POST without a token → 403. The smoke account was deleted afterwards.
- **Rejected by the permission system, rightly:** a cleanup command that force-killed every `python.exe`. It was replaced by stopping the one server by its PID.
- **Caught during review:** an f-string column list in `repo/users.py` was rewritten as literal SQL, to keep the "no f-strings near execute(" audit clean.
- **Owner to-do before the defence:** explain CSRF to a non-programmer and point at `csrf_protect`; explain why unknown emails still hash a dummy password; explain SameSite=Lax versus the token.

## P6 · Decks (F2) and the first authorisation tests
- **Author:** Claude (CSS and templates at AI level 4; the SQL at level 3, where the owner must be able to explain every clause).
- **Planted-bug check** (6 bugs): `user_id` filter dropped from get (3 tests fail), from update (3) and from the list (1); `COUNT(*)` instead of `COUNT(c.id)`, which counts an empty deck as 1 card (1); `<` instead of `<=` for due, a §25 defence bug (2); `user_id` dropped from **delete** initially **survived**.
  - **Why it survived:** the route checks ownership with `get_with_counts` first, so the unsafe DELETE never runs over HTTP.
  - **Fix:** repo-level authorisation tests, so every query protects itself even if a future route forgets its check (defence in depth).
- **Caught during review, again:** an f-string in a test's SQL (with a `noqa`). Replaced with `psycopg.sql.Identifier`. A grep for `execute(f"` across `app/` and `tests/` now finds nothing.
- **Query budget:** a `CountingConnection` test proves `/decks` with 30 decks runs exactly 2 queries: the user, plus one query for every deck and its counts.
- **Kept:** ids above BIGINT range return a clean 404 instead of a Postgres "out of range" 500. The delete confirmation is a required checkbox rather than an extra GET page.

## P7 · Cards (F3): add, edit, delete, search, pagination
- **Author:** Claude.
- **Applied the lesson from P6:** every card write proves ownership inside its own SQL (`INSERT … SELECT … WHERE d.user_id`, `UPDATE … FROM decks`, `DELETE … USING decks`), and repo-level authorisation tests cover all six card functions.
- **A trap found while designing:** browsers send textarea line breaks as `\r\n`. Without normalising them, a 500-character front with line breaks would fail the database's `char_length` CHECK. `normalize_text` now stores `\n`, and a test covers it.
- **Planted-bug check** (7 bugs): no LIKE escaping (5 tests fail); editing resets the schedule (1); `user_id` dropped from update (1) and from create (1); no CRLF normalisation (1); no clamp to the last page (1). All caught.
- **Tooling note:** Git Bash rewrites backslashes in arguments passed to Windows programs, so sed and argv-based mutations silently failed to apply. A small Python mutator that checks the match count (`mutate.py` in the scratchpad) now reports "NOT APPLIED" instead of giving a false all-clear.
- **Query budget:** the deck page with a search and page 2 runs exactly 4 queries (user, deck with counts, matching count, page of cards).

## P8 · Study session (F4): queue and review API, study.js
- **Author:** Claude.
- **Planted-bug check** (9 bugs):
  - Caught: `<` instead of `<=` in the queue (3 tests fail); review date ignoring the time zone (1); a new-card limit counted per deck instead of per user (1); `was_new` never set (4); fake previews (1); no user filter on the review lock (11).
  - **No row lock** survived the rollback-based tests, which can't show locking. Fixed with a real two-connection test on committed data: tab 1 holds the lock, and tab 2 hits `lock_timeout` instead of reading the stale row.
  - **No explicit version check** survived as an *equivalent* mutant, because `UPDATE … WHERE version = expected` still produces the 409. The reverse mutation also survives. Both guards are kept as defence in depth.
- **Caught during review:** the answer region was `aria-live` but hidden and then shown, which many screen readers don't announce. It's now always present and empty until reveal.
- **Measured:** EXPLAIN before and after 0004 (DECISIONS D-IDX): 52.8 ms with a sequential scan vs 1.6 ms with an index scan, on 200k cards.
- **Not verified automatically:** `study.js` was syntax-checked with `node --check` and reviewed by reading, but not run in a real browser. A test guards against `innerHTML`. Driving the real UI (keyboard flow, retry, summary) is in scope for P16's accessibility and phone pass; the owner should also try a session by hand.

## P9 · Dashboard and stats (F5)
- **Author:** Claude.
- **Planted-bug check** (8 bugs, all caught on the first run): no zero-filling (5 tests fail); retention including new cards (1); an off-by-one 30-day window (1); hardest cards sorted ascending (1); the chart counting every user's reviews (1); the new tile ignoring the daily limit (1); no 20-review minimum for retention (8); `<` instead of `<=` in the due tile (1).
- **Query budget:** the dashboard runs exactly 5 queries (user, one `FILTER` summary for every tile plus retention, streak dates, hardest cards, decks), proven with `CountingConnection`.
- **Caught during review:** a template line choosing between two identical strings (`"day streak" if … else "day streak"`) was simplified. A P5 test that looked for the email on the old placeholder dashboard was updated.
- **Not verified automatically:** `dashboard.js` passed `node --check` and was reviewed by reading. Rendering in a real browser is part of P16.

## P10 · Dictionary helper (F6, §13)
- **Author:** Claude.
- **Real data first:** recorded one real success (`ephemeral`) and one real 404 as fixtures before writing the parser. That showed the spec's illustrative output (an adjective with an example) doesn't match today's data (a noun, no examples), so "no example" is handled as the normal case.
- **Planted-bug check** (8 bugs): no cache (1 test fails); a 404 retried (1); no backoff sleep (1); no retry (3); no word validation (1); the cache never expiring (1).
  - **No timeout** and **no URL encoding** initially **survived**. httpx already encodes spaces, so the "ice cream" test couldn't tell the difference. Added assertions on the request's timeout extension (3.0 s) and an apostrophe case (`don%27t`); both are caught now.
- **Live check:** one real lookup through uvicorn: 292 ms from the API, then 31 ms from the cache with an identical result; an unknown word → 404; invalid → 400. The test user and the cache row were deleted afterwards.
- **Privacy:** requests to the third-party API carry a generic `User-Agent` and only the word. No user data is sent.

## P11 · AI card generator (F7, §14)
- **Author:** Claude. The **prompt** in `app/ai/prompt.txt` is the owner's responsibility under §22 ("You write and iterate on the prompt yourself, measured by the eval"). Claude's version is a first draft for P12's eval to measure.
- **SDK usage checked against the bundled Claude API reference** (structured outputs via `output_config.format`, `anthropic.APIError` hierarchy, `usage.*`, `max_retries=0`). Nothing guessed.
- **Caught during review:**
  1. The reservation had to commit **before** the model call, otherwise a 30 s call holds the row lock. Tests get a `NoCommitConnection` so those commits stay inside the rollback.
  2. A comment claimed the route re-raises the 503. It catches and renders it, so the second commit is defence in depth; the comment was corrected.
  3. The first concurrency test was sequential and couldn't detect a missing lock. An interleaved test was added, and it does.
  4. The spec's exact "unavailable — you can still add cards by hand" wording is now used.
- **Planted-bug check** (10 bugs, all caught): no retry on bad output (2 tests fail); no quota check (4); no quota row lock (1, via the interleaved test); counting only `ok` generations (2); extra keys passed through (1); no 20-card cap (2); a UTC day instead of the local day (1); the notes delimiter not neutralised (1); save truncating instead of revalidating (1); a missing key crashing (1).
- **Not yet done:** nothing has been sent to the real model; no `LLM_API_KEY` is configured. P12 runs the eval against the real API, with the owner's key and consent.

## P13 · CSV import/export (F8) and settings (F9)
- **Author:** Claude. The CSV parser was test-first as the spec requires: `f806551` red (`ModuleNotFoundError`), `54acd59` green (27/27 on the first run).
- **Planted-bug check** (10 bugs, all caught on the first run): no CSV-injection defusing (2 tests fail); BOM not stripped (3); partial import on bad rows (2); duplicates imported (1); no 1 MB limit (1); any extension accepted (1); no row limit (1); a password change without the current password (1); deleting an account without the email (1); a fake time zone accepted (1).
- **Caught during review:**
  - Starlette spools uploads over 1 MB to a temp file on disk, which conflicts with §15. Fixed by raising the spool limit to the 2 MB body cap.
  - **An f-string SQL query in a test, for the third time.** This time the fix is structural: `test_no_string_sql.py` scans the whole codebase (and has a self-test proving it catches f-string and `+` SQL).
- **Owner note:** with F8 and F9 done, every Must and Should feature is built. What remains is the real-model eval (P12, needs a key) and Week 4: deploy, attack day, quality pass, ops, docs.

## P15 · Attack day on production
- **Author:** Claude. Full report in `ATTACK_DAY.md`; the probes are in `scripts/attack_day.py`.
- **Result:** all 12 rows of §15 hold on production; the two-user authorisation test passes in production (14 routes, all 404).
- **Bug found:** a NUL byte in any form field or query parameter → `psycopg.DataError` → 500. Predicted from reading the code, confirmed live (error id `5b0f3543`, traceback in the Render logs), reproduced by new tests (red), then fixed with an app-wide `reject_nul_bytes` guard (green).
- **Surprise:** Render's Cloudflare edge blocks the best-known SQL-injection strings before they reach the app. The SQL-injection row was therefore re-proven with variants that do reach Recall, verified by its `X-Request-ID`, so the result doesn't depend on that edge.
- **My own mistakes, caught:** a Windows console encoding crash in the first run of the script; a test that followed a redirect it meant to inspect; `# fmt: skip` markers that hid long lines from the formatter.

## P16 · Quality pass: accessibility, responsiveness, performance (§16)
- **Author:** Claude. Report and checklist in `QUALITY.md`. New tools: `scripts/ui_check.py` (Playwright + axe-core, local only), `scripts/contrast_check.py` (also in CI via `tests/test_contrast.py`).
- **Found and fixed:** six problems, plus a WCAG 2.5.3 label mismatch (details in QUALITY.md). Three were behaviour bugs that every HTTP-level test had missed: a double Space grading a card; autofocus lost after "add another"; `hidden` elements still displayed. The third was visible **only in a screenshot**; every DOM-level check said the element was hidden. A check for that whole class of bug is now part of the browser pass.
- **Mistakes in my own tooling along the way:** a timing script that expected 200 from a redirect; a checker that read focus before the next page had loaded; one that ignored a deliberate 404; a loop that ended on the wrong condition; deck names that collided with an earlier run's leftovers. Each was diagnosed before being called fixed. One intermittent `fill` timeout was seen once and not reproduced in three later runs.
- **Still owed by the owner:** the real-phone check (QUALITY.md has the list).

## P17 · Backups, restore and the timed drill (§21)
- **Author:** Claude. Procedures and results in RUNBOOK.md.
- **Drill on production:** backup 35.3 s; second Neon database + restore 30.5 s; app up and demo login 29.4 s. **59.9 s restore-to-login, 95.2 s in total.** The restored copy matched production row for row. The drill database was deleted afterwards.
- **Bugs in my own script, caught in the local rehearsal before production:** the "never write inside the repo" guard compared `C:/…` (from git) with `/c/…` (from the shell) and never triggered. It left an empty `.dump.partial` in a git-ignored `backups/` folder. Fixed by normalising both paths. A failing dump now deletes its partial file, and `*.dump.partial` is ignored everywhere.
- **Honest limits:** backups are manual (the data at risk is everything since the last one); scheduling is in IDEAS.md.

## P18 · Final documentation and defence preparation
- **Author:** Claude.
- **Added:** README (problem, screenshots, architecture diagram, setup, tests and coverage gaps, cost estimate, known limitations); DEFENCE.md (all 20 §25 questions answered with file:line); ACCEPTANCE.md (§24 item by item); WORKFLOW.md (delegate-or-write rules learned); EVALS.md (status: pending a key); DECISIONS for `due_on` DATE vs TIMESTAMPTZ and the CI red-✗ proof (PR #19, `mergeStateStatus: BLOCKED`).
- **Checked rather than assumed:** the README's counts (30 decision entries, not "35+"; over 60 planted bugs per REVIEW_LOG) and every file:line in DEFENCE.md, read from the code.
- **Honest gaps, listed in ACCEPTANCE.md:** the real-model eval (needs an API key); the real-phone check; the demo video; the defence itself. Those are the owner's.
- **Avoided:** "proving" the merge block by actually trying to merge the failing PR. If protection had been off, that would have put a failing test on `main`. GitHub's reported merge state is the proof.
