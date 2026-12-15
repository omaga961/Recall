# Recall

[![CI](https://github.com/omaga961/Recall/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/omaga961/Recall/actions/workflows/ci.yml)

A spaced-repetition flashcard web app: it works out when you are about to forget something, then asks you about it at that point.

**Live:** https://recall-w3k7.onrender.com

**Try it without signing up:** log in as `demo@recall.test` with the password `recall-demo-4d48400d54`. It's a demo account with two decks and three weeks of study history, and this password is used nowhere else. Please don't change it.

> ⏳ **First visit slow?** Recall runs on Render's free plan, which puts the app to sleep after 15 minutes without traffic. The first request then takes about a minute to wake it; after that it's fast.

## The problem it solves

People forget most of what they study within days, and re-reading notes barely helps. Two techniques work much better: **active recall** (testing yourself instead of re-reading) and **spacing** (reviewing just before you'd forget, at gaps that grow each time). Nobody can track by hand which of 400 facts is due today. Recall does it: each day it shows only the cards that are due, you grade yourself **Again / Hard / Good / Easy**, and the **SM-2** algorithm decides when you see each card next, from tomorrow to months away.

Two helpers make decks quick to fill: a **dictionary look-up** for vocabulary cards, and an **AI card generator** that turns pasted notes into suggested cards for you to tick, edit and save.

## Screenshots

| Study (answer revealed, keyboard: Space · 1–4) | On a phone (360–390 px) |
|---|---|
| ![Study screen](docs/screenshots/study-desktop.png) | ![Study screen on a phone](docs/screenshots/study-phone.png) |

| Dashboard: due today, streak, 30-day chart, retention, hardest cards | A deck: add cards, look up, AI, CSV, search |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Deck page](docs/screenshots/deck.png) |

## Features

| | Feature | |
|---|---|---|
| F1 | Accounts: Argon2id passwords, signed session cookie, CSRF tokens, lock-out after 5 failed logins | ✅ |
| F2 | Decks, with every count from one SQL query | ✅ |
| F3 | Cards: add ("add another" flow), edit without resetting the schedule, literal search, pagination | ✅ |
| F4 | Study session: SM-2, no page reloads, keyboard only, Again re-queued, double-click safe (409) | ✅ |
| F5 | Dashboard: due, new, streak, 7-day reviews, zero-filled 30-day chart, retention, hardest cards | ✅ |
| F6 | Dictionary look-up: 3 s timeout, one retry, 30-day shared cache, 30/min per user | ✅ |
| F7 | AI card generator: validated output, preview with tick boxes, 10/day quota, graceful fallback | ✅ (eval pending a key) |
| F8 | CSV import (all or nothing, row-numbered errors) and export (formula-safe) | ✅ |
| F9 | Settings: time zone, new cards/day, password, delete account | ✅ |

## Architecture

```mermaid
flowchart LR
  B["Browser<br/>Jinja pages + 4 small JS files"] -- "forms (POST + CSRF token)<br/>fetch /api/* (X-CSRF-Token)" --> R
  subgraph R["Render · Docker · uvicorn"]
    direction TB
    M["Middleware<br/>security headers · request id + log<br/>body limit · signed session"] --> D["App-wide dependencies<br/>CSRF check · NUL guard"]
    D --> RT["routes/ (thin)"]
    RT --> S["services/<br/>study · generator · dictionary · csv_io"]
    RT --> RP["repo/ (all SQL, parameterised,<br/>every query filtered by user_id)"]
    S --> RP
    S --> P["pure core<br/>scheduler.py (SM-2) · clock.py"]
  end
  RP -- "psycopg 3 pool<br/>pooled, sslmode=require" --> N[("Neon Postgres 18")]
  S -- "httpx · 3 s" --> DA["dictionaryapi.dev"]
  S -- "httpx · 30 s" --> L["OpenRouter<br/>openrouter/free"]
```

- **Stack:** Python 3.14 · FastAPI · Jinja2 · vanilla JS · PostgreSQL 18 via psycopg 3 (**no ORM**, hand-written SQL) · Argon2id · Docker · GitHub Actions · Render + Neon.
- **Layering:** routes only read input and return pages; all SQL lives in `app/repo/`; `scheduler.py` and `clock.py` are pure functions with no web or database imports (enforced by tests).
- **Decisions** (30 entries, each with options and trade-offs): [DECISIONS.md](DECISIONS.md). **Security proofs on production:** [ATTACK_DAY.md](ATTACK_DAY.md). **Quality pass:** [QUALITY.md](QUALITY.md). **Operations:** [RUNBOOK.md](RUNBOOK.md).

## Local setup

Requirements: Python 3.14, Docker Desktop, Git.

```bash
git clone https://github.com/omaga961/Recall.git && cd Recall
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # Windows: copy .env.example .env, then set SECRET_KEY
docker compose up -d               # starts PostgreSQL 18 (databases recall + recall_test)
python -m app.migrate              # creates the tables; safe to run any time
APP_ENV=development DEMO_PASSWORD=choose-one python scripts/seed.py   # optional demo data
uvicorn app.main:app --reload      # http://127.0.0.1:8000
```

Set `LLM_API_KEY` to an [OpenRouter](https://openrouter.ai/keys) key in `.env` to enable the AI generator (the default `LLM_MODEL=openrouter/free` uses free models only); without it the generator shows its "unavailable" message and everything else works.

## Tests

```bash
pytest                                   # 459 tests, against a real Postgres (recall_test)
ruff check . && ruff format --check .    # lint + format, as in CI
pytest --cov=app --cov-report=term-missing
```

CI runs all of this on every push and PR, plus migrations and `pip-audit`, with a Postgres 18 service container and no secrets. `main` is protected: a red check blocks the merge ([proof](DECISIONS.md)).

**Coverage: 98%** (1,514 statements, 31 not covered). **What isn't covered, and why:**
- **The real connection pool, app startup/shutdown, and the real HTTP and LLM clients** (`db.py`, `main.py` lifespan, the `get_*` dependency defaults). Tests replace them with a rolled-back connection and fakes, so CI needs no network or secrets. They were exercised instead by the container tests, the live deploy, the smoke test and attack day.
- **A safety net that can't be reached while the row lock is held** (`services/study.py`, the second 409 path).
- **Rare error branches:** a malformed `Content-Length`; a CSV that makes the `csv` module itself raise; the register race that hits the UNIQUE constraint.

**Beyond unit tests:**
- **Planted-bug checks:** over 60 deliberate bugs across the phases, each caught (REVIEW_LOG.md).
- **`scripts/attack_day.py`:** every security row against a live URL.
- **`scripts/ui_check.py`:** Playwright + axe-core at 3 screen widths, 149 checks.
- **`scripts/contrast_check.py`:** WCAG contrast, in CI.

## Cost per AI generation

**$0.** The generator goes through [OpenRouter](https://openrouter.ai) with `LLM_MODEL=openrouter/free`, a router that only picks free models (D-LLM-2). The price is a different limit: OpenRouter allows about **50 free requests a day per account** (1,000 a day once $10 of credit has been bought, still not spent) and about 20 a minute. With 10 generations per user per day, the free tier covers a handful of active users, not 1,000. Past that, set `LLM_MODEL` to a paid model; a small one costs ≈ $0.001 per generation (about 1,600 input + 1,500 output tokens), so ≈ **$80/month for 1,000 users × 3 a day**. Every generation's real token counts are stored in `ai_generations`, and the 20-case eval (EVALS.md) runs once a key is set (pending).

## Known limitations ("what it can't do yet")

- **Backups are manual** (RUNBOOK.md); the data at risk is everything since the last one. A nightly job is the next step.
- **Sessions are signed cookies:** logging out clears this browser's cookie, but a copied cookie stays valid until it expires (14 days). A server-side session table would allow revocation.
- **The login lock-out is per email,** so someone can lock you out for 15 minutes on purpose (DECISIONS D7).
- **The dictionary rate limit is in memory** (resets on restart; fine for one instance). **English words only.**
- **The AI generator's real-model eval hasn't run yet** (needs an API key); its cost above is an estimate.
- **Free hosting:** about a minute of cold start after 15 idle minutes.
- **Deliberately out of scope** (spec §4): images/audio on cards, sharing decks, email (verification, reset, reminders), "Sign in with Google", a mobile app.

## Project documents

| Document | What's in it |
|---|---|
| [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) | The build plan, phases P0–P18 |
| [DECISIONS.md](DECISIONS.md) | Every decision with options and trade-offs |
| [ATTACK_DAY.md](ATTACK_DAY.md) | All 12 security rows, attacked on production |
| [QUALITY.md](QUALITY.md) | Accessibility, responsiveness and performance results; the real-phone checklist |
| [RUNBOOK.md](RUNBOOK.md) | "Site is down" checklist, backup/restore, the timed restore drill |
| [DEFENCE.md](DEFENCE.md) | The 20 defence questions, answered with file:line |
| [ACCEPTANCE.md](ACCEPTANCE.md) | The §24 final checklist, item by item, with evidence and what's left |
| [REVIEW_LOG.md](REVIEW_LOG.md) · [WORKFLOW.md](WORKFLOW.md) · [CLAUDE.md](CLAUDE.md) | AI paperwork (spec §22) |
| [EVALS.md](EVALS.md) | The AI eval: pending an API key |
