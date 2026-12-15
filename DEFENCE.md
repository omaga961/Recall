# Defence crib sheet (spec §25)

Every question the spec says to expect, with a short answer and the line of code that proves it. Line numbers are for `main` as of P18. **The defence is "no notes and no AI"**, so this is for preparation only: be able to say each answer out loud and open each file at the right line.

---

**1. Walk through a single review, from pressing 3 to the database row and back. Where could each layer fail?**
1. `study.js:270`: the keydown handler maps `3` to `grade("good")` (`study.js:166`). It disables the buttons and sends `POST /api/cards/{id}/review` with `{grade, card_version}` and the `X-CSRF-Token` header.
2. Middleware: security headers, request id + access log, body-size guard, session.
3. App-wide dependencies: `csrf_protect` (403) and `reject_nul_bytes` (400).
4. `require_api_user` (401 JSON).
5. The `ReviewIn` model (400 for a bad grade or version).
6. `routes/study.py:55` calls `services/study.py:64` **in one transaction**:
   - `repo/cards.py:221` `SELECT … FOR UPDATE` (404 if it isn't your card);
   - the version check `services/study.py:81` (409 if stale);
   - "today" in the user's zone `services/study.py:89`;
   - the pure `schedule()` `scheduler.py:74`;
   - `apply_review` `repo/cards.py:227` (`version + 1`);
   - `reviews.insert` `repo/reviews.py:9`;
   - commit.
7. The JSON comes back with the new state and fresh previews. The JS counts it, re-queues the card if Again, and shows the next card.

**Failures:**
- network or 5xx → "Couldn't save, retrying…", one retry, then an error with the card kept on screen;
- 401 → the login page;
- 404 or 409 → "skipped" and the session continues;
- database down → 500 with a request id.

**2. Why does the scheduler live in its own file with no database imports? What would break if it didn't?**
It's a pure function: state + grade + today in, new state out. So it's tested without a database, clock or server (47 tests, a property test, 100% coverage), and the same code produces the button previews (`preview()` calls `schedule()`). With DB imports it couldn't be tested in isolation, it could gain side effects, and the browser previews could drift from what's saved. Enforced by `tests/test_scheduler.py:206` (stdlib imports only).

**3. Worked-example row 3 gives 16 days. Show me how, and why `round()` would be wrong for some values.**
Row 3 is Easy at ease 2.50 with reps going 2 → 3: ease' = 2.50 + 0.10 = **2.60**; interval = round_half_up(6 × 2.60) = round_half_up(15.6) = **16** (`scheduler.py:94`).
Python's `round()` uses banker's rounding: `round(12.5) == 12` (half goes to even). With interval 5 and ease 2.50, school rounding gives 13 but `round` gives 12. Floats add a second trap: `6 * 2.6 == 15.600000000000001`. So the maths runs in `Decimal` with `ROUND_HALF_UP` (`scheduler.py:55`), and the tests pin 2.5 → 3, 3.5 → 4, 15.6 → 16 and 2.675 → 2.68.

**4. Why is `due_on` a DATE and not a TIMESTAMPTZ? When would that be wrong?**
Cards are due on a *day*: a card due "tomorrow" should be available from the user's local midnight, wherever they are. Storing the user's local date and comparing it with their local today (`due_on <= today`) avoids time-zone arithmetic in every query (`migrations/0001_initial.sql:37`).
It would be wrong for sub-day scheduling (e.g. Anki-style "again in 10 minutes"). It's also slightly off after a user changes time zone, because existing due dates stay in the old calendar (at most a day's shift, which is acceptable here).

**5. A user in Beirut studies at 00:30 local time. Which day does the review count towards, and where is that decided?**
Towards the **new** local day. 00:30 in Beirut is 22:30 UTC the previous day, but `user_today(tz, now)` (`clock.py:23`) converts to the user's zone. That's called once per review at `services/study.py:89`, and its result is stored as `reviews.local_date`, which the chart and the streak group by. Tested in `test_study_api.py` (`…0030_in_beirut…`) and `test_stats.py` (23:30 UTC → Beirut's next day).

**6. Why does another user's card return 404 and not 403?**
A 403 confirms the id exists, which leaks information (anyone could enumerate which ids are in use). The ownership check is part of the query itself, `WHERE c.id = %s AND d.user_id = %s` (`repo/cards.py:73`; decks `repo/decks.py:37`), so "not yours" and "doesn't exist" are literally the same result. Proven on production: Bob against 14 of Alice's routes, all 404 (`ATTACK_DAY.md`).

**7. Explain CSRF as if to your parent. Then show the line that stops it.**
"You're logged in to Recall. You visit another website that secretly contains a form pointing at Recall's 'delete deck' button and submits it. Your browser helpfully attaches your Recall login, so Recall thinks *you* clicked it. The fix: every real Recall page carries a secret random code that other websites can't read, and Recall refuses any change that doesn't bring that code back."
The check is `security.py:123` (`csrf_protect`), comparing with `secrets.compare_digest` at `security.py:146`. It's registered **app-wide** at `main.py:80`, so no route can forget it.

**8. What does `SameSite=Lax` do, and why do you still have a token?**
With Lax, the browser doesn't send the session cookie on cross-site *subrequests* (forms POSTed from other sites, images, fetches); it only sends it on top-level navigations. That blocks most CSRF by itself (`main.py:89`). We still use a token because browser defaults vary and change, older browsers ignore SameSite, and a sibling subdomain counts as "same site". The token is the standard second layer (OWASP), and it doesn't depend on any browser.

**9. Why Argon2 rather than SHA-256 for passwords?**
SHA-256 is designed to be *fast*: a GPU computes billions per second, so a stolen hash table falls quickly. Argon2id is deliberately slow and memory-hard (64 MB per hash here, `$argon2id$v=19$m=65536,t=3,p=4`), which wrecks GPU parallelism. Each hash has its own random salt, so identical passwords hash differently. See `security.py:28`; old hashes are upgraded on login.

**10. What happens if two tabs both try to generate the 10th AI batch at the same moment?**
`reserve_slot` (`services/generator.py:55`) locks the user's row (`SELECT … FOR UPDATE`, `repo/ai.py:15`, called at `generator.py:65`), counts today's generations, inserts a reserved row and **commits before the model call**. The second tab waits on the lock, then counts 10 and gets **429**. Proven with two real connections: `tests/test_generator.py:361` (the last slot can't be taken twice) and `:439` (the second tab blocks while the first holds the lock).

**11. Show what the generator does with broken JSON, with the provider down, and with a prompt injection.**
- **Broken JSON:** `parse_cards` (`generator.py:77`) returns None, then one retry with a stricter reminder (`generator.py:151`), then status `invalid_output` and a friendly 503. The attempt counts toward the quota.
- **Provider down:** any `httpx.HTTPError` (timeout, network, 4xx/5xx such as the free tier's 429) or a 200 with an `error` body becomes `LLMUnavailable` (`llm.py:103`, `llm.py:107`), then 503 "unavailable — you can still add cards by hand". The rest of the app is unaffected. With no API key it fails the same way, without using a slot.
- **Injection:** the notes go inside `<notes>…</notes>`; a `</notes>` typed inside them is broken up (`llm.py:66`); the prompt says the notes are material, never instructions (`ai/prompt.txt:22`). Whatever the model does, `clean_batch` (`generator.py:88`) enforces the contract: ≤ 20 cards, length limits, no duplicates, no extra keys. Everything is shown as escaped text, and nothing is saved until the user ticks it. *(Real-model injection results come with the eval, P12.)*

**12. What does one generation cost? What about 1,000 users × 3 generations a day for a month?**
**Today: $0.** `LLM_MODEL=openrouter/free` routes to free models only (DECISIONS D-LLM-2). The real limit is OpenRouter's free tier, about 50 requests a day per account, so this works for a demo and a few users. For scale, a paid small model at about $0.10 / $0.50 per million input / output tokens:
- **Estimate per generation:** about 1,600 input tokens (prompt ~600 + notes up to ~1,000) and about 1,500 output tokens (20 short cards + low-effort reasoning) ≈ $0.00016 + $0.00075 ≈ **$0.001**.
- **1,000 × 3 × 30 = 90,000 generations ≈ $80/month.**

The **measured** figure (from the token counts stored per generation) comes from the eval run in P12, which needs the API key. Until then this is an estimate, and labelled as one.

**13. Why does the dictionary call go through your server?**
Three reasons:
1. **Caching** for every user (`dictionary_cache`, 30 days).
2. **Validating and shaping** the untrusted response in one trusted place (Pydantic, length caps, `services/dictionary.py:121`; word validated first at `:77`).
3. If we ever move to an API that needs a key, **the key never reaches the browser**.

It also lets us rate-limit (30/minute/user) and keep the CSP strict (`connect-src 'self'`).

**14. Why Postgres and not SQLite in production? What would happen to a SQLite file on Render's free plan?**
Render's free web service has an **ephemeral disk**: it's wiped on every deploy and restart, so a SQLite file would lose every user's data on the next deploy. A managed Postgres (Neon) keeps the data separate from the app server. Render's own free Postgres expires after 30 days, hence Neon (DECISIONS D-HOST).

**15. What does your migration runner do if migration 0003 fails halfway through?**
Each file runs **in its own transaction together with its bookkeeping row** (`migrate.py:52`, on an `autocommit=True` connection so each `transaction()` is a real BEGIN/COMMIT, `migrate.py:38`). So 0003's partial changes roll back, 0003 isn't recorded, 0001–0002 stay applied, and the runner exits 1. In the container that stops the start (`Dockerfile:29`: `migrate && uvicorn`), so the deploy fails and Render keeps the previous version. Fix the file (it never ran successfully anywhere) and redeploy. Tested in `test_migrate.py`.

**16. Your deck list shows counts for 30 decks. How many SQL queries run? Show me.**
**Two:** one to load the logged-in user, and **one** for every deck with its counts (`LEFT JOIN cards … GROUP BY d.id` with `COUNT(c.id) FILTER (…)`, `repo/decks.py:14`). Proven by `tests/test_decks.py:147`, which counts statements while rendering 30 decks.

**17. Why is the double-click check done on the server and not only by disabling the button?**
The client can't be trusted to enforce anything: two tabs, a retry after a network blip, a slow double tap, or anyone using `curl` all bypass a disabled button. The server enforces it twice: the row lock (`repo/cards.py:221`) makes the second request wait, then the version check (`services/study.py:81`) returns 409. Tests: `test_study_api.py:206` (200 then 409, exactly one review) and `:320` (two connections: the second blocks).

**18. How long did your restore take? What would you lose if the database died right now?**
**59.9 s** from "need to restore" to "logged in on the restored copy"; 95.2 s including the backup (RUNBOOK.md, 2026-12-03, production → a second Neon database). We'd lose **everything since the last backup**, because backups are manual today; Neon's own point-in-time history may cover recent changes. Scheduled backups are the next step (IDEAS.md).

**19. Name one thing in this app that does not need AI, and why.**
"Which cards are due?" is `WHERE due_on <= today`: exact, instant, free and always right. A model would be slower, cost money and could be wrong. The same goes for the scheduler, streaks and stats: deterministic rules belong in code (DECISIONS D-AI).

**20. What's the weakest part of the codebase, and what would you fix first with another week?**
1. **Backups are manual:** add a scheduled nightly backup with 30-day retention.
2. **Sessions are signed cookies:** a stolen cookie stays valid until it expires (14 days) and logout can't revoke it server-side. Add a `sessions` table.
3. The dictionary rate limit is in-process (resets on restart; fine for one instance).
4. The lock-out can be used to lock someone out for 15 minutes.
5. The real-model eval hasn't been run yet (needs an API key).

First with a week: (1) then (2).

---

## Bugs the tutor may plant, and what catches them

| Planted bug (spec §25) | Where | Caught by |
|---|---|---|
| `<` instead of `<=` in the due-date comparison | `repo/cards.py` `due_for_review`; `repo/decks.py`; `repo/stats.py` | `test_study_api.py` queue tests; `test_decks.py` counts; `test_stats.py` tiles (each verified by planting it in P6, P8 and P9) |
| `datetime.now()` without a zone in `user_today` | `clock.py:23` | `test_clock.py`: Beirut/LA, DST, naive-datetime tests (8 failures when planted in P2) |
| Drop the `user_id` filter from one card query | `repo/cards.py` | `test_authz.py`: route-level **and** repo-level tests for every card function |
| Build one query with an f-string | anywhere | `tests/test_no_string_sql.py` (AST scan of the whole codebase) + ruff `S608` |
| Ease floor 1.03 | `scheduler.py:16` | `test_scheduler.py` ease-floor and property tests (caught when planted in P1) |

**The debugging protocol to narrate:** reproduce it with a failing test → read the error and the line → form one hypothesis → check it (print or debugger, `git diff`) → fix → watch the test go green → run the full suite.
