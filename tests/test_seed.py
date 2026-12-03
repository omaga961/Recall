"""The demo seed script (spec appendix B)."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest

from app.clock import compute_streak
from app.security import verify_password

SEED_PATH = Path(__file__).resolve().parent.parent / "scripts" / "seed.py"
spec = importlib.util.spec_from_file_location("seed", SEED_PATH)
seed_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed_module)

TODAY = date(2026, 12, 1)
PASSWORD = "demo-password-for-tests"


def count(conn, table):
    from psycopg import sql

    query = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
    return conn.execute(query).fetchone()["n"]


def test_seed_creates_the_demo_account(conn):
    message = seed_module.seed(conn, PASSWORD, TODAY)
    assert message.startswith("Created demo@recall.test: 2 decks, 25 cards")

    user = conn.execute("SELECT * FROM users").fetchone()
    assert user["email"] == "demo@recall.test"
    assert verify_password(user["password_hash"], PASSWORD)
    decks = conn.execute("SELECT name FROM decks ORDER BY name").fetchall()
    assert [d["name"] for d in decks] == ["English Vocabulary", "World Capitals"]
    assert count(conn, "cards") == 25
    assert 40 <= count(conn, "reviews") <= 90  # "about 60"

    dates = [r["local_date"] for r in conn.execute("SELECT DISTINCT local_date FROM reviews")]
    assert min(dates) >= date(2026, 11, 10)  # within the last 3 weeks
    assert compute_streak(dates, TODAY) >= 2  # the dashboard has a streak to show
    assert conn.execute("SELECT count(*) AS n FROM cards WHERE due_on IS NULL").fetchone()["n"] > 0


def test_card_states_match_their_replayed_history(conn):
    seed_module.seed(conn, PASSWORD, TODAY)
    rows = conn.execute(
        """
        SELECT c.id, c.ease, c.interval_days, c.version,
               (SELECT r.ease_after FROM reviews r WHERE r.card_id = c.id
                ORDER BY r.reviewed_at DESC LIMIT 1) AS last_ease,
               (SELECT count(*) FROM reviews r WHERE r.card_id = c.id) AS n
        FROM cards c WHERE c.due_on IS NOT NULL
        """
    ).fetchall()
    assert rows
    for row in rows:
        assert row["ease"] == row["last_ease"]
        assert row["version"] == row["n"] + 1


def test_seed_is_safe_to_run_twice(conn):
    seed_module.seed(conn, PASSWORD, TODAY)
    assert "already exists" in seed_module.seed(conn, PASSWORD, TODAY)
    assert count(conn, "users") == 1 and count(conn, "cards") == 25


@pytest.mark.parametrize("app_env", ["production", "test", ""])
def test_seed_refuses_outside_development(monkeypatch, capsys, app_env):
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    assert seed_module.main() == 1
    assert "Refusing to run" in capsys.readouterr().err


def test_seed_requires_a_demo_password(monkeypatch, capsys):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    assert seed_module.main() == 1
    assert "DEMO_PASSWORD" in capsys.readouterr().err
