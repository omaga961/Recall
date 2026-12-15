# Decisions

Each entry records the options considered and why one was chosen. Numbering follows IMPLEMENTATION_PLAN.md §2; the remaining entries are written as each phase lands.

## D1 · Who writes the scheduler, the clock and the migration runner
- **Context:** spec §22 sets AI level 0–2 for the SM-2 scheduler, the clock/streak logic and the migration runner, so the student writes them by hand.
- **Options:** (a) follow §22 and hand-write all three; (b) let Claude write them as well.
- **Decision:** (b), made by the project owner on 2026-12-01.
- **Consequences:** a human still has to explain any 20 lines in the defence (§25). To make that possible: why-comments on non-obvious lines, a test-first workflow for the scheduler, clock and CSV parser, a defence crib sheet in phase P18, and a full reread in week 4.

## D2 · AI generation quota counts every attempt
- **Decision:** every row in `ai_generations` counts toward the daily quota, whether its status is `ok`, `invalid_output` or `error`. A slot is reserved before the LLM call. Notes that fail validation, and a missing API key, are rejected before reserving a slot.
- **Why:** it caps spend even when the provider or the prompt misbehaves, and the check-and-reserve is a single short transaction.

## D3 · The new-card limit is per user, across all decks
- **Decision:** N = `new_cards_per_day` − (reviews today where `was_new`), counted across all of the user's decks.
- **Why:** this matches the spec wording and the `users.new_cards_per_day` column. Per-deck limits would need a schema change.

## D4 · Deck names are unique per user, ignoring case
- **Decision:** a unique index on `(user_id, lower(name))`, plus a CHECK that rejects names that are empty or only spaces.
- **Why:** "Biology" and "biology" in one account would confuse anyone. The index leads with `user_id`, so it also serves per-user deck lookups.

## D-MIG · Our own migration runner instead of Alembic
- **Options:** (a) Alembic; (b) a ~50-line runner over numbered `.sql` files.
- **Decision:** (b), as the spec asks.
- **Trade-offs:** we write raw SQL anyway (no ORM), so Alembic's autogenerate gives us nothing. The runner shows exactly what a migration tool does: a bookkeeping table, ordering, one transaction per file, and a non-zero exit on failure. What we give up: downgrades, and locking against two deploys migrating at once. On a single free Render instance that race can't happen.
- **Test-only trick:** the failure tests point the runner at a throwaway schema with `options=-c search_path=…` in the connection string, so they never touch the real test schema.

## D7 · Login lock-out window
- **Rule:** 5 failed logins for one email within 15 minutes, counted since that email's last successful login → HTTP 429. Attempts made while locked are **not** recorded.
- **Why not record locked attempts:** if they counted, an attacker hammering the account would keep it locked forever, which is a denial of service against the real user. Without them, the lock lifts exactly 15 minutes after the 5th failure.
- **Why keyed by email:** it works the same for emails that have no account, so the lock-out doesn't reveal which emails exist. Unknown emails also run a full Argon2 check against a dummy hash, so their timing matches too.
- **Known gap:** an attacker can lock a victim out for 15 minutes by guessing badly on purpose. Per-IP limits would help, but behind Render's proxy the IP address needs care; this is noted for later.

## D27 · Sessions: a signed cookie holding only the user id
- **Choice:** Starlette `SessionMiddleware`. The cookie is signed with `SECRET_KEY`, HttpOnly, `SameSite=Lax`, `Secure` in production, and lasts 14 days. It holds only `user_id`, the CSRF token and pending flash messages.
- **On login:** the session is cleared and a new CSRF token is issued.
- **Trade-off:** the session lives in the cookie itself, so logging out clears it in *this* browser, but a copied cookie stays valid until it expires (there is no server-side session table to revoke). That's acceptable for this project given HttpOnly, Secure and a strict CSP. The fix would be a `sessions` table, at the cost of one more query per request.

## D-CSRF · Synchronizer token, checked by one app-wide dependency
- **How:** `csrf_protect` is registered as a dependency of the whole FastAPI app, so it runs before every route and no POST handler can forget it. It reads the `X-CSRF-Token` header (fetch) or the `csrf_token` form field (HTML forms), never a JSON body, and compares with `secrets.compare_digest`.
- **Why a token when SameSite=Lax already exists:** browser defaults vary and change. The token is the standard second layer (OWASP).

## D28 · PostgreSQL 18 everywhere
- **Context:** the plan assumed 17. The Neon project `winter-breeze-90803204` was created on PG 18 (verified: `18.7`).
- **Decision:** use `postgres:18` for Compose, the CI service container, and `pg_dump`/`pg_restore` (run through Docker, so client version = server version).
- **Note:** PG 18 images store data under `/var/lib/postgresql/18/`, so `compose.yaml` mounts the volume at `/var/lib/postgresql`.

## D30 · No server-side prepared statements
- **Decision:** every connection uses `prepare_threshold=None`.
- **Why:** after five runs of the same query, psycopg 3 switches to server-side prepared statements by default. In production, the app connects through Neon's pooled (PgBouncer) endpoint, where consecutive transactions can land on different server connections, so a prepared statement can vanish between uses. Turning preparation off costs little at this scale and removes that failure mode.

## D29 · Python 3.14 everywhere
- **Decision:** Python 3.14 for the venv, CI and the Docker image. Every pinned dependency installed cleanly from wheels on 3.14 (checked in P0).

## D5 · Searching for % and _
- **Problem:** in SQL `LIKE`, `%` and `_` are wildcards, so a naive search for "100%" would match "100 apples".
- **Decision:** the search is **literal**. `like_pattern()` escapes `\`, `%` and `_` (backslash first) and every query says `ESCAPE '\'`. The user's text is still passed as a parameter, never pasted into SQL.
- **Proof:** tests search for `100%` and `a_b` and check that only the literal matches come back. A planted "no escaping" bug fails 5 tests.

## D6 · Lenient pagination
- **Decision:** `?page=` is read as text. Anything that isn't a positive whole number means page 1, and a number past the end shows the last page. No input ever produces a 422 or an empty page.

## D-IDX · The (deck_id, due_on) index, measured with EXPLAIN ANALYZE
- **Setup:** 200 decks × 1,000 cards (200,000 rows) in the local Postgres 18, inside a transaction that was rolled back. The query was the study queue's "due cards in one deck" query.
- **Without the index** (the schema as of 0003): `Parallel Seq Scan on cards`. Every row was read and about 200,000 were discarded by the filter. **52.8 ms.**
- **With `cards_deck_due_idx`** (0004): `Index Scan using cards_deck_due_idx`, with both conditions (`deck_id = …` and `due_on <= …`) as the index condition, touching only the 247 matching rows. The rows also come out already sorted by `due_on`, so the sort is nearly free. **1.6 ms.**
- **Conclusion:** about 33× faster at this size, and the gap grows with the table, because the scan is linear and the index lookup isn't. The column order matters: `deck_id` (equality) first, `due_on` (range) second.

## D10–D12 · Study-session behaviour the spec leaves open
- **D10:** "Again" re-queues the card in the browser **with the new version from the review response** (and fresh previews), so grading it a second time in the same session isn't rejected as stale.
- **D11:** a 409 (the card changed in another tab) → "This card changed in another tab. It was skipped." and the session continues.
- **D12:** a 404 during review (card or deck deleted elsewhere) → "This card no longer exists. It was skipped." A 404 on the queue → "This deck no longer exists."
- **D13:** the queue response adds `next_due_on`, so an empty deck can say "Next card due in 3 days".
- **Double-click protection, three layers:** buttons are disabled while a request is in flight; the row is locked with `SELECT … FOR UPDATE` so the second request waits; then the version check (and, behind it, `UPDATE … WHERE version = expected`) answers 409. Tests prove that each server layer works on its own.

## D24 · The chart is hand-drawn SVG, not Chart.js
- **Options:** (a) Chart.js from a CDN; (b) about 90 lines of vanilla JS drawing SVG `<rect>`s.
- **Decision:** (b).
- **Why:**
  - Our Content-Security-Policy is `script-src 'self'`. A CDN script would mean loosening it, or self-hosting a library of roughly 200 KB that is twice our whole CSS + JS budget.
  - One bar chart doesn't need a library.
  - SVG scales cleanly from 360 px to 1440 px through its `viewBox`.
  - Accessibility: the SVG has an `aria-label` summary and a `<title>` per bar, plus a visually hidden table with the same numbers for screen readers.
- **Cost:** no animations or interactive legends, which we don't need.

## D32 · What the dashboard tiles mean
- **Due today:** cards across all decks with `due_on <= ` the user's local today.
- **New available:** `min(unstudied cards, the remaining new-card allowance today)`. That's what the user could really start today, not just how many unstudied cards exist.
- **Streak:** `clock.compute_streak` over the distinct `local_date`s; it stays alive through today if yesterday had reviews.
- **Reviews in the last 7 days:** the local dates today − 6 … today.
- **Retention:** reviews of already-learned cards (`NOT was_new`) in the last 30 local days answered Good or Easy, as a percentage, shown only from 20 such reviews. The counts come from SQL `FILTER`; Python only divides.
- **Hardest cards:** the top 5 by "Again" count in the last 30 days (ties go to the older card), each linked to its edit page.

## D14–D18 · Dictionary helper details
- **D14 · Accepted words:** ASCII letters, `-`, `'` and spaces, starting with a letter, 1–40 characters, after collapsing spaces and lower-casing. The API is English-only, so `café` gets a 400. Anything else is rejected **before** any network call.
- **D15 · What's cached:** only successful lookups, as the small shaped object, for 30 days. A 404 or a broken response isn't cached, so a fixed upstream (or a newly added word) works on the next try.
- **D16 · A garbage body counts as "unavailable":** a 200 that isn't JSON, or JSON of the wrong shape, or with no usable definition, → 503 `dictionary_unavailable`. The parser is a tolerant Pydantic model (defaults everywhere, extra keys ignored), so missing keys or empty lists can't crash anything.
- **D17 · Rate limit:** 30 lookups per minute per user, using an in-process sliding window. It resets on restart and isn't shared between instances, which is acceptable for one instance and a politeness limit. (The security-critical login lock-out lives in the database.)
- **D18 · Example sentence:** the first non-empty `example` anywhere in the first entry, or none. A real recorded response (`ephemeral`, December 2026) has **no examples at all** and leads with a noun sense, so "no example" is the normal case, not an edge case.
- **Retry rules:** a timeout, network error or 5xx → one retry after 0.5 s. A 404 is never retried, and nor is any other 4xx (e.g. an upstream 429), since retrying won't help.

## D-AI · Is AI the right tool for the card generator? (spec §14, answered first)
- **Yes, here.** Turning free-form lecture notes into question/answer pairs means understanding the language: which sentence is a fact, what a fair question about it is, and how short the answer can be. No SQL query or regular expression can do that. The cost of a mistake is low, because the AI only *suggests*: every card is shown to the user, ticked or unticked, editable, and validated twice before it's saved.
- **Where AI would be the wrong tool: "which cards are due today?"** That has one exact answer, which `WHERE due_on <= today` computes instantly, for free, and correctly every time. A model would be slower, cost money, and could be wrong. The same goes for the scheduler, the streak and the statistics: they are deterministic rules, so they're code.

## D-LLM · How the generator talks to the model
- **Model:** `claude-haiku-5-5` (the current small tier, $0.10 / $0.50 per million input / output tokens), as the spec asks for a small, cheap model. It's configurable through `LLM_MODEL`, with no code change.
- **Structured outputs:** `output_config.format` with a JSON Schema (`{"cards": [{"front", "back"}]}`, `additionalProperties: false`). It makes bad output rarer, not impossible, so the server still parses and validates every card (D19, D20).
- **Effort `low`:** extraction doesn't need deep reasoning, and lower effort means fewer billed thinking tokens.
- **Timeouts:** 30 s per call with the SDK's automatic retries **off**, otherwise one generation could take 90 s. The only retry is ours: one, with a stricter reminder, when the output isn't valid JSON in the right shape.
- **`max_tokens` 8,000:** enough for 20 maximum-length cards plus reasoning, and a hard cap on the cost of any single call.
- **Refusal or truncation** (`stop_reason` `refusal` / `max_tokens`) → treated as invalid output.
- **Prompt injection:** the notes sit inside `<notes>…</notes>`. A `</notes>` typed inside the notes is broken up so it can't close the block early, and the system prompt says everything inside is material, never instructions. Whatever the model does, the contract caps the result at 20 validated cards, shown as escaped text. The real-model injection cases run in the eval (P12), and their results are recorded in `EVALS.md`.

## D-LLM-2 · Switch to OpenRouter's free models (owner decision, 2026-12-09)
- **Why:** the owner wants the generator to cost nothing. OpenRouter offers free models behind one OpenAI-compatible API, so this was a change inside `app/services/llm.py`, as the wrapper was designed for.
- **Model:** `LLM_MODEL=openrouter/free` by default: OpenRouter's router that picks among the free models available at that moment. Free models come and go, so a router is more durable than a pinned name; any model id ending in `:free` can be pinned instead, with no code change.
- **Client:** a plain `httpx` POST to `/api/v1/chat/completions` (the `anthropic` SDK and five packages only it needed were removed). 30 s timeout, no automatic retries, same as before.
- **Structured outputs:** sent as `response_format: json_schema` (strict). A free model that doesn't support it ignores it and relies on the prompt; the generator validates every reply anyway (D19, D20). Not forcing `require_parameters` keeps more free models eligible.
- **Failures → `LLMUnavailable`:** timeouts, network errors, any 4xx/5xx (401 bad key, 429 free-tier daily limit, 502 upstream) and a 200 that carries an `error` object or no choices. `finish_reason` `length` / `content_filter` → invalid output, as `max_tokens` / `refusal` were.
- **Trade-offs:** free models are rate-limited (about 50 requests a day per account, 20 a minute) and generally weaker than a paid small model, so more replies may fail validation and use the one retry. Free models' providers may also log prompts; the notes are study material, and the app's own logs still never contain them. The quota (10 a day per user, counting every attempt) is unchanged.
- **Supersedes** the model, `output_config`, effort and stop-reason details of D-LLM above; the 30 s timeout, `max_tokens` 8,000 and the prompt-injection defences still hold.

## D2 (implementation) · The quota, race-free
- In one short transaction: lock the user's row (`SELECT … FOR UPDATE`) → count this user's `ai_generations` inside their **local** day (`local_day_bounds_utc`) → refuse with 429 at the quota → insert a row with status `error` → **commit**, then call the model. That row is updated to `ok` / `invalid_output` and committed again with the token counts.
- **Proof:** an interleaved two-connection test shows a second tab blocks while the first holds the lock; a sequential test shows the second tab is refused once the first has taken the last slot.

## D22–D23 · CSV import and export
- **Export:** UTF-8 with a byte-order mark (so Excel shows accents, Arabic and emoji correctly), the header `front,back,hint`, `\r\n` line endings, and quotes only where needed (the `csv` module). A cell starting with `= + - @ TAB CR` gets a leading `'`, so a spreadsheet shows it as text instead of running it as a formula (CSV injection).
- **Import:** `.csv` extension; ≤ 1 MB (read at most 1 MB + 1 byte, then 413); `utf-8-sig` decoding (anything else, including a renamed `.exe` → "isn't UTF-8 text"); a header with `front` and `back` (any case, any order, extra columns ignored, `hint` optional); ≤ 1,000 cards; blank lines skipped.
- **All or nothing:** every row is validated first. Any problem → nothing is saved and every problem is listed as "Row N: …", where **N counts the header as row 1**, matching what a spreadsheet shows (D23). Otherwise everything is inserted in one transaction, skipping fronts already in the deck or earlier in the file (ignoring case).
- **Known limitation:** a card whose text really does start with `=` is exported as `'=…`, and re-importing keeps the apostrophe. The round-trip test uses cards that don't start with formula characters.
- **Uploads never touch the disk:** Starlette spills multipart files over 1 MB into a temporary file. `MultiPartParser.spool_max_size` is set to the 2 MB request limit, so every accepted upload stays in memory and is only parsed as text.

## D25 · Settings: one page, three forms
- `/settings` POST carries a hidden `action`: `preferences` (time zone checked against the real IANA list; new cards per day 0–100), `password` (current password required, F1 rules, new session afterwards), `delete_account` (type the email to confirm → cascade-delete everything → logged out).

## D-SQL · A test enforces "no SQL built from strings"
- `tests/test_no_string_sql.py` parses every Python file in the project and fails if any `execute(...)` call gets SQL built with an f-string, `%` or `+`. It was added after the same mistake (an f-string table name in a test) was caught by hand three times (P6, P7, P13), so the rule no longer depends on remembering it.

## D-HOST · Hosting: Render (app) + Neon (database)
- **Options for the database:** (a) Render's own free Postgres; (b) SQLite on the Render instance; (c) Neon's free Postgres.
- **Decision:** (c) Neon.
- **Why:** Render's free Postgres **expires 30 days after creation**. SQLite on Render's free web service would be **wiped on every deploy or restart**, because the disk isn't persistent, so every user's data would vanish. Neon's free plan has no time limit and 1 GB of storage. Its compute sleeps when idle and wakes in well under a second, and it keeps the data independent of the app server.
- **Region:** the Render service runs in **Ohio**, the same AWS region (us-east-2) as the Neon project, so each query stays inside one region.
- **Connection:** Neon's **pooled** endpoint with `sslmode=require` (`DATABASE_URL`), with server-side prepared statements off (D30).
- **Deploys:** Render builds the `Dockerfile` from `main` on every merge. Branch protection means only CI-green code gets there. Migrations run in the container's start command, so a failed migration fails the deploy and the previous version keeps serving.
- **Secrets:** `SECRET_KEY` (newly generated, different from development) and `DATABASE_URL` exist only in Render's environment settings; they were passed in by a script and never printed or committed. `LLM_API_KEY` isn't set yet, so the generator answers "unavailable" (§14 graceful fallback) until it is.
- **Known cost of the free plan:** the app sleeps after 15 minutes idle, and the first request takes about a minute (noted in the README and RUNBOOK).

## D-HOST (follow-up) · Auto-deploy needs Render's GitHub App
- **Found on 2026-12-03:** the service was created from the repo's public URL, which lets Render *build* it but gives Render no way to hear about new commits. The merges of #14 and #15 were never deployed automatically (auto-deploy showed "on", yet the only deploy was the first one).
- **Interim:** deploys are triggered with `render deploys create srv-dc8ramm1egvs73dar33g --commit <sha> --wait`, run only after a PR has merged with green CI.
- **Proper fix (owner action):** connect GitHub to Render (install the Render GitHub App on `omaga961/Recall`) so every merge to `main` deploys by itself, as spec §21 step 6 intends. Not done with a CI "deploy hook" secret instead, because the spec requires CI to need no secrets.

## D-HOST (resolved) · Auto-deploy works
- The owner connected GitHub to Render on 2026-12-03. The merge of PR #17 deployed by itself (`trigger=new_commit`, live in about a minute). Manual deploys are now only for rollbacks.

## D-BACKUP · Backups: pg_dump through Docker, restore only into an empty database
- **Tooling:** `scripts/backup.sh` and `scripts/restore.sh` run `pg_dump`/`pg_restore` from the `postgres:18` image, so the client version always matches the server. They're not installed locally on purpose.
- **Safety:**
  - connection strings travel as environment variables, never as arguments;
  - backups are refused inside the repo, are written as `.partial` first and verified with `pg_restore --list`, and are deleted on failure;
  - a restore is refused if the target has any tables.
- **Neon:** backups use the direct (non-pooled) endpoint, because `pg_dump` needs a real session.
- **Drill:** 59.9 s from "need to restore" to "logged in on the restored copy"; 95.2 s including the backup (RUNBOOK.md).
- **Known gap:** backups are manual, so the data at risk is "everything since the last backup". A scheduled job is in IDEAS.md.

## D-DATE · `due_on` is a DATE, not a TIMESTAMPTZ
- **Options:** (a) `due_on TIMESTAMPTZ`, an exact moment; (b) `due_on DATE`, the user's local calendar day.
- **Decision:** (b).
- **Why:** cards are due on a *day*, not at a minute. A card due "tomorrow" should be available from the moment the user's local tomorrow starts, wherever they live. With a DATE, the queue is one comparison, `due_on <= user's today`, where "today" comes from `clock.user_today(tz, now)`. With a timestamp, every query would need "end of the user's local day, converted to UTC", which is easy to get wrong around DST. Every *moment* (`reviewed_at`, `created_at`) is still a TIMESTAMPTZ in UTC. Only the due *day* is a date.
- **When it would be wrong:** scheduling shorter than a day (e.g. "show again in 10 minutes"), which SM-2 doesn't need. Also, after a user changes time zone, existing due dates stay in their old calendar: at most a day's shift, which we accept.

## D-CI-PROOF · A failing test turns CI red and blocks the merge (spec §20)
- **Done 2026-12-03:** branch `ci-proof-failing-test` added `assert 1 + 1 == 3` and opened PR #19.
- **Result:** both runs failed (`FAILED tests/test_ci_proof.py::test_this_fails_on_purpose`, "1 failed, 459 passed"), and GitHub reported the PR's merge state as **`BLOCKED`** (`gh pr view 19 --json mergeStateStatus`), because the required `test` check failed under branch protection.
- **Evidence:** `docs/screenshots/ci-red-run.png` (the red ✗ run) and `docs/screenshots/ci-red-pr.png` (the PR with its failed commit). GitHub shows the "Merging is blocked" box only to signed-in maintainers. The PR was closed unmerged and the branch deleted.
