# Recall

[![CI](https://github.com/omaga961/Recall/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/omaga961/Recall/actions/workflows/ci.yml)

A spaced-repetition flashcard web app: it works out when you are about to forget something, then asks you about it at that point.

**Live:** https://recall-w3k7.onrender.com

**Try it without signing up:** log in as `demo@recall.test` with the password `recall-demo-4d48400d54`. It's a demo account with two decks and three weeks of study history, and this password is used nowhere else. Please don't change it.

> ⏳ **First visit slow?** Recall runs on Render's free plan, which puts the app to sleep after 15 minutes without traffic. The first request then takes about a minute to wake it; after that it's fast.

> 🚧 Screenshots and the architecture diagram arrive in the final documentation phase.

## Local setup

Requirements: Python 3.14, Docker Desktop, Git.

```bash
git clone https://github.com/omaga961/Recall.git && cd Recall
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # Windows: copy .env.example .env — then set SECRET_KEY
docker compose up -d               # starts PostgreSQL 18 (databases recall + recall_test)
python -m app.migrate              # creates the tables; safe to run any time
uvicorn app.main:app --reload      # http://127.0.0.1:8000/healthz
```

Every day:

```bash
pytest
ruff check . && ruff format --check .
```
