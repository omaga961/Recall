# CLAUDE.md — working on Recall

Recall is a spaced-repetition flashcard web app: FastAPI + Jinja2 + vanilla JS + PostgreSQL 18.
The build plan, with phases P0–P18 and decisions D1–D33, is in `IMPLEMENTATION_PLAN.md`. Read it before starting a phase.

## Commands
```
docker compose up -d                 # local Postgres 18 (databases: recall, recall_test)
.venv\Scripts\activate               # Windows   |  source .venv/bin/activate on macOS/Linux
pip install -r requirements-dev.txt
python -m app.migrate                # (from P3) apply migrations
uvicorn app.main:app --reload
pytest
ruff check . && ruff format --check .
```

## Rules (non-negotiable)
- **No ORM.** All SQL is hand-written in `app/repo/`, parameterised with `%s` / `%(name)s`. Never build SQL with f-strings, `+` or `.format()`.
- Every query on user-owned data filters by the logged-in `user_id`. Another user's id → **404**, never 403.
- `app/scheduler.py` and `app/clock.py` are pure: no imports from FastAPI, psycopg or `app.routes`/`app.repo`.
- Business logic never imports FastAPI. Routes stay thin.
- Never read the clock directly in business code. Use the `get_now()` dependency and `user_today()`.
- Jinja autoescape stays on; never `|safe` on user data. JS writes user text with `textContent`, never `innerHTML`.
- Every POST carries a CSRF token (form field `csrf_token` or header `X-CSRF-Token`).
- Never edit a migration file after it has been committed to `main`. Add a new numbered file instead.
- Tests never call real external services (dictionary API, LLM). Use the fakes in `tests/`.
- No secrets in git. `.env` is ignored; `.env.example` holds fakes only.
- `pytest`, `ruff check .` and `ruff format --check .` must pass before every commit.
- Scope freeze from P11 onward: new ideas go to `IDEAS.md`.

## AI-level override (spec §22)
The spec reserves the scheduler, the clock/streak logic and the migration runner for hand-writing. **The project owner overrode this on 2026-12-01** (DECISIONS.md D1): Claude writes those too. Because a human must still defend every line, comment *why* on every non-obvious line in `scheduler.py`, `clock.py`, `migrate.py` and `security.py`, and keep the scheduler, clock and CSV parser test-first.

## Infrastructure
- GitHub `omaga961/Recall` (public). `main` is protected: PRs only, and the `test` check must pass.
- **Production:** https://recall-w3k7.onrender.com. Render web service `srv-dc8ramm1egvs73dar33g` (Docker, free, Ohio) **auto-deploys every merge to `main`**. Neon project `winter-breeze-90803204`, database `recall` (PG 18): the app uses the pooled URL, backups the direct one.
- Merges and anything touching production happen only with the owner's explicit approval.
- `pg_dump`/`psql` are not installed locally: use `docker run --rm postgres:18 ...` (the backup scripts do).

## Operational scripts
- `scripts/seed.py`: demo account (requires `APP_ENV=development` and `DEMO_PASSWORD`).
- `scripts/backup.sh` / `scripts/restore.sh`: see RUNBOOK.md.
- `scripts/attack_day.py <url>`: every §15 security row against a live URL.
- `scripts/ui_check.py`: real-browser checks (Playwright + axe-core; `pip install -r requirements-ui.txt`).
- `scripts/contrast_check.py`: WCAG contrast (also runs in CI).

## Layout
`app/` (config, main, db, migrate, clock, scheduler, security, repo/, services/, routes/, templates/, static/) · `migrations/` · `tests/` · `evals/` · `scripts/`. See IMPLEMENTATION_PLAN.md §4.
