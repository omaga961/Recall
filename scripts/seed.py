"""Create the demo account (spec appendix B): `python scripts/seed.py`.

A demo user with two decks, World Capitals (15 cards) and English Vocabulary (10 cards), plus
about 60 reviews spread over the last 3 weeks, so the dashboard chart, streak and retention
have something to show.

Rules:
- It refuses to run unless APP_ENV=development, so it can't hit production by accident. To seed
  the live demo account on purpose, run it from a laptop with APP_ENV=development and
  DATABASE_URL pointing at production (decision D33).
- The password comes from the DEMO_PASSWORD environment variable; it's never written in code.
- Safe to run twice: if the demo user exists, it does nothing.
- Card states aren't invented: every past review is replayed through the real scheduler, so
  ease, intervals and due dates are exactly what real studying would have produced.
"""

import os
import random
import sys
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # run from anywhere

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.scheduler import CardState, Grade, schedule  # noqa: E402
from app.security import hash_password  # noqa: E402

DEMO_EMAIL = os.environ.get("DEMO_EMAIL", "demo@recall.test")
DEMO_TIMEZONE = "UTC"

WORLD_CAPITALS = [
    ("What is the capital of France?", "Paris"),
    ("What is the capital of Japan?", "Tokyo"),
    ("What is the capital of Lebanon?", "Beirut"),
    ("What is the capital of Canada?", "Ottawa"),
    ("What is the capital of Australia?", "Canberra"),
    ("What is the capital of Brazil?", "Brasília"),
    ("What is the capital of Egypt?", "Cairo"),
    ("What is the capital of Kenya?", "Nairobi"),
    ("What is the capital of Turkey?", "Ankara"),
    ("What is the capital of New Zealand?", "Wellington"),
    ("What is the capital of Morocco?", "Rabat"),
    ("What is the capital of South Korea?", "Seoul"),
    ("What is the capital of Argentina?", "Buenos Aires"),
    ("What is the capital of Norway?", "Oslo"),
    ("What is the capital of Vietnam?", "Hanoi"),
]

ENGLISH_VOCABULARY = [
    ("ephemeral", "(adjective) lasting for a very short time"),
    ("ubiquitous", "(adjective) present or found everywhere"),
    ("meticulous", "(adjective) showing great attention to detail"),
    ("candid", "(adjective) truthful and straightforward; frank"),
    ("pragmatic", "(adjective) dealing with things sensibly and realistically"),
    ("resilient", "(adjective) able to recover quickly from difficulties"),
    ("ambiguous", "(adjective) open to more than one interpretation"),
    ("benevolent", "(adjective) well meaning and kindly"),
    ("diligent", "(adjective) having or showing care in one's work"),
    ("eloquent", "(adjective) fluent or persuasive in speaking or writing"),
]


def _insert_deck(conn, user_id: int, name: str, description: str, pairs) -> list[int]:
    deck_id = conn.execute(
        "INSERT INTO decks (user_id, name, description) VALUES (%s, %s, %s) RETURNING id",
        (user_id, name, description),
    ).fetchone()["id"]
    return [
        conn.execute(
            "INSERT INTO cards (deck_id, front, back) VALUES (%s, %s, %s) RETURNING id",
            (deck_id, front, back),
        ).fetchone()["id"]
        for front, back in pairs
    ]


def _replay(conn, card_id: int, days: list[date], rng: random.Random) -> int:
    """Review a card on each given day, in order, exactly as the app would."""
    state, due = CardState(ease=2.5, interval_days=0, repetitions=0, lapses=0), None
    for i, day in enumerate(days):
        grade = rng.choices(list(Grade), weights=[1, 2, 6, 2])[0]
        state, due = schedule(state, grade, day)
        moment = datetime.combine(day, time(19, rng.randrange(60)), tzinfo=UTC)
        conn.execute(
            "INSERT INTO reviews (card_id, grade, was_new, ease_after, interval_after,"
            " reviewed_at, local_date) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (card_id, grade.name.lower(), i == 0, Decimal(str(state.ease)),
             state.interval_days, moment, day),
        )  # fmt: skip
    conn.execute(
        "UPDATE cards SET ease = %s, interval_days = %s, repetitions = %s, lapses = %s,"
        " due_on = %s, version = %s WHERE id = %s",
        (Decimal(str(state.ease)), state.interval_days, state.repetitions, state.lapses,
         due, len(days) + 1, card_id),
    )  # fmt: skip
    return len(days)


def seed(conn, password: str, today: date) -> str:
    """Create the demo data in `conn`'s transaction. Returns a one-line summary."""
    if conn.execute("SELECT 1 FROM users WHERE email = %s", (DEMO_EMAIL,)).fetchone():
        return f"{DEMO_EMAIL} already exists; nothing to do."

    user_id = conn.execute(
        "INSERT INTO users (email, password_hash, timezone) VALUES (%s, %s, %s) RETURNING id",
        (DEMO_EMAIL, hash_password(password), DEMO_TIMEZONE),
    ).fetchone()["id"]
    capitals = _insert_deck(
        conn, user_id, "World Capitals", "Countries and capitals", WORLD_CAPITALS
    )
    vocabulary = _insert_deck(
        conn, user_id, "English Vocabulary", "Words worth knowing", ENGLISH_VOCABULARY
    )

    rng = random.Random(42)  # noqa: S311 — demo data, not security: deterministic on purpose
    reviews = 0
    # Studied on most of the last 21 days, including yesterday and today, so the streak shows.
    study_days = sorted(
        {today - timedelta(days=n) for n in range(21) if n < 6 or rng.random() < 0.7}
    )
    # 12 capitals and 6 words have history; the rest stay new for the visitor to study.
    for card_id in capitals[:12] + vocabulary[:6]:
        first = rng.randrange(len(study_days) // 2)
        days = study_days[first :: rng.choice([2, 3, 4])][:5]
        reviews += _replay(conn, card_id, days, rng)
    return f"Created {DEMO_EMAIL}: 2 decks, 25 cards, {reviews} reviews."


def main() -> int:
    if os.environ.get("APP_ENV") != "development":
        print("Refusing to run: set APP_ENV=development (see the docstring).", file=sys.stderr)
        return 1
    password = os.environ.get("DEMO_PASSWORD", "")
    if not 10 <= len(password) <= 128:
        print("Set DEMO_PASSWORD (10–128 characters) for the demo account.", file=sys.stderr)
        return 1

    from app.config import settings  # after the APP_ENV check

    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        print(seed(conn, password, datetime.now(UTC).date()))  # commits on clean exit
    return 0


if __name__ == "__main__":
    sys.exit(main())
