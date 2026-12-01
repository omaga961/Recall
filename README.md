# Recall

[![CI](https://github.com/omaga961/Recall/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/omaga961/Recall/actions/workflows/ci.yml)

A spaced-repetition flashcard web app: it works out when you are about to forget something, then asks you about it at that point.

> 🚧 Work in progress. Screenshots, the live link, the CI badge and architecture notes arrive in later phases.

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
