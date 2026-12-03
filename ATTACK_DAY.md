# Attack day (spec §15, §21 step 8)

**Target:** production, https://recall-w3k7.onrender.com, on 2026-12-03.
**Method:** `scripts/attack_day.py` (rerunnable) with two throwaway accounts, "Alice" and "Bob", that delete themselves afterwards, plus direct checks of the production database, the git history and the dependencies. Deliberately gentle: no load testing, 6 login attempts against our own test account, one oversized upload.

**Result: all 12 rows hold.** One real bug was found (row 9: NUL bytes caused a 500). It's fixed in this PR with tests.

| # | Threat | Attack tried on production | Observed | Where the defence lives |
|---|---|---|---|---|
| 1 | Stolen database | Read the production `users` table directly | Columns: id, email, password_hash, timezone, new_cards_per_day, created_at. The hash is `$argon2id$v=19$m=65536,t=3,p=4$…` (1/1 users argon2id). No password anywhere. | `app/security.py` `hash_password` / `_hasher` (Argon2id); passwords never logged (`tests/test_auth.py::test_passwords_never_reach_the_logs`) |
| 2 | SQL injection | Search and log in with `' OR 1=1 --`, `x' OR 'a'='a`, `1' or '1'='1`, `'; select 1; --`, `%' --` | **The best-known payloads never reach Recall:** Render's Cloudflare edge answers 403 "Blocked", with no `X-Request-ID`. The variants that do reach the app: searches → 200, "No cards match"; logins → 400, nobody logged in. | Every query is parameterised in `app/repo/*.py`; LIKE wildcards are escaped in `repo/cards.py` `like_pattern`. `tests/test_no_string_sql.py` scans the whole codebase for string-built SQL. |
| 3 | Broken authorisation (IDOR) | Bob against 14 of Alice's routes: view/rename/delete deck, add/edit/delete card, edit page, study page, queue, review, export, import, AI page, AI save | **All 404.** No response mentions Alice's deck; her deck and card are unchanged (version still 1). | `WHERE … AND d.user_id = %s` in every query in `app/repo/`; `routes/decks.py` `owned_deck`; `tests/test_authz.py` (route- and repo-level) |
| 4 | XSS | Deck name and card text containing `<script>alert(1)</script>` and `<img src=x onerror=alert(1)>` | Escaped (`&lt;script&gt;`) on the deck list, deck page and edit page. The study screen writes with `textContent`; `study.js` contains no `innerHTML`. A strict CSP (`script-src 'self'`) would block inline script anyway. | Jinja autoescape (`app/templating.py`); `app/static/js/study.js`; CSP in `app/middleware.py` |
| 5 | CSRF | As Alice (logged in): delete her deck with no token, with a forged token, and as a cross-site form (`Origin: https://evil.example`); review via fetch without the header | **403 × 4**; the deck still exists | `app/security.py` `csrf_protect` (app-wide dependency, `secrets.compare_digest`); `SameSite=Lax` cookie |
| 6 | Session theft | Inspect the cookie; log in and compare | `HttpOnly`, `Secure`, `SameSite=Lax`; the decoded payload holds only `csrf_token` and `user_id`; a **new cookie value on login** | `app/main.py` `SessionMiddleware(https_only=…)`; `app/sessions.py` `start_user_session` |
| 7 | Brute-force login | 6 wrong passwords for Bob, then the right one | `400 × 5, 429`, then **429 even with the right password** | `app/security.py` `attempt_login` (5 failures in 15 minutes per email, stored in `login_attempts`) |
| 8 | Leaked secrets | Scan all 33 commits on all branches for `sk-ant`, `npg_`, Neon URLs with passwords, `LLM_API_KEY=…`, long `SECRET_KEY=…`, private keys | 0 matches; `.env` never committed; only `.env.example` tracked. Production secrets exist only in Render's environment. | `.gitignore`, `.dockerignore`; DECISIONS D-HOST |
| 9 | Error leaks | A deck name containing a NUL byte | **A real 500.** The page showed only "Something went wrong" plus error id `5b0f3543`. The production log has the full traceback under that id: `psycopg.DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes`. **No leak, but a bug → fixed below.** | `app/middleware.py` `RequestContextMiddleware` (logs the traceback with the id; renders `error.html`) |
| 10 | Vulnerable dependencies | `pip-audit -r requirements.txt` | No known vulnerabilities; CI (which runs it on every push) is green on `main` | `.github/workflows/ci.yml` |
| 11 | Uploads | A 5 MB CSV; a Windows program renamed to `.csv` | **413**; **400** ("isn't UTF-8 text"). Never written to disk (the spool limit equals the 2 MB request cap). | `app/middleware.py` `BodySizeLimitMiddleware`; `app/routes/csv_routes.py`; `app/services/csv_io.py`; `app/main.py` `MultiPartParser.spool_max_size` |
| 12 | Clickjacking and sniffing | Read the response headers | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, CSP `frame-ancestors 'none'`, HSTS | `app/middleware.py` `SecurityHeadersMiddleware` |

## The bug attack day found: NUL bytes → 500

- **What:** PostgreSQL `TEXT` can't store `\x00`. Any form field or query parameter containing one (a deck name, card text, a search, even the login email, which is written to `login_attempts`) crashed the request with a 500.
- **Why the tests missed it:** every test used printable text. "Unusual but valid input" isn't the same as "malicious input".
- **Fix:** `reject_nul_bytes` in `app/security.py`. It's an app-wide dependency like `csrf_protect`, so it covers every route, including future ones. It checks the path, every query parameter and every form field, and answers **400** `invalid_characters` with a clear message. Uploaded files are left to the CSV parser, which already rejects NUL with its own message.
- **Tests:** `tests/test_input_guard.py`, written first and seen failing with the same `psycopg.DataError` as production: deck name, card text, search, login (no attempt recorded), the API JSON envelope, and Arabic, emoji and curly quotes still accepted.
- **Verification after deploy:** rerun `scripts/attack_day.py`; row 9 must now answer 400.

## An extra layer we didn't build: Cloudflare
Render's edge network (Cloudflare) blocks well-known attack strings like `' OR 1=1 --` before they reach Recall. That's welcome, but **Recall doesn't rely on it**: every row above was proven with requests that reached our own code (they carry Recall's `X-Request-ID`) and in the test suite, which runs without any edge.
