"""The schema enforces its own rules, independently of the Python code (spec §9)."""

from datetime import date

import psycopg
import pytest
from psycopg import sql


def make_user(conn, email="a@example.com") -> int:
    return conn.execute(
        "INSERT INTO users (email, password_hash) VALUES (%s, 'x') RETURNING id", (email,)
    ).fetchone()["id"]


def make_deck(conn, user_id, name="Biology") -> int:
    return conn.execute(
        "INSERT INTO decks (user_id, name) VALUES (%s, %s) RETURNING id", (user_id, name)
    ).fetchone()["id"]


def make_card(conn, deck_id) -> int:
    return conn.execute(
        "INSERT INTO cards (deck_id, front, back) VALUES (%s, 'Q', 'A') RETURNING id", (deck_id,)
    ).fetchone()["id"]


def violates(conn, query, params=()) -> bool:
    """Run `query` inside a savepoint; True if the database rejected it."""
    try:
        with conn.transaction():
            conn.execute(query, params)
    except psycopg.errors.CheckViolation, psycopg.errors.UniqueViolation:
        return True
    return False


def test_new_card_defaults_live_in_the_database(conn):
    card_id = make_card(conn, make_deck(conn, make_user(conn)))
    card = conn.execute("SELECT * FROM cards WHERE id = %s", (card_id,)).fetchone()
    assert float(card["ease"]) == 2.50
    assert (card["interval_days"], card["repetitions"], card["lapses"]) == (0, 0, 0)
    assert card["due_on"] is None  # new: never studied
    assert card["version"] == 1


def test_user_defaults(conn):
    user = conn.execute("SELECT * FROM users WHERE id = %s", (make_user(conn),)).fetchone()
    assert user["timezone"] == "UTC"
    assert user["new_cards_per_day"] == 20


def test_email_must_be_lower_case_and_unique(conn):
    make_user(conn, "a@example.com")
    query = "INSERT INTO users (email, password_hash) VALUES (%s, 'x')"
    assert violates(conn, query, ("A@example.com",))
    assert violates(conn, query, ("a@example.com",))


def test_deck_names_are_unique_per_user_ignoring_case(conn):
    alice, bob = make_user(conn, "alice@example.com"), make_user(conn, "bob@example.com")
    make_deck(conn, alice, "Biology")
    query = "INSERT INTO decks (user_id, name) VALUES (%s, %s)"
    assert violates(conn, query, (alice, "biology"))
    assert not violates(conn, query, (bob, "Biology"))  # another user may reuse the name


@pytest.mark.parametrize("name", ["", "   ", "x" * 81])
def test_bad_deck_names_are_rejected(conn, name):
    user = make_user(conn)
    assert violates(conn, "INSERT INTO decks (user_id, name) VALUES (%s, %s)", (user, name))


def test_card_text_length_limits(conn):
    deck = make_deck(conn, make_user(conn))
    query = "INSERT INTO cards (deck_id, front, back, hint) VALUES (%s, %s, %s, %s)"
    assert not violates(conn, query, (deck, "f" * 500, "b" * 2000, "h" * 200))
    assert violates(conn, query, (deck, "f" * 501, "b", None))
    assert violates(conn, query, (deck, "f", "b" * 2001, None))
    assert violates(conn, query, (deck, "f", "b", "h" * 201))
    assert violates(conn, query, (deck, "", "b", None))


def test_scheduling_bounds(conn):
    card = make_card(conn, make_deck(conn, make_user(conn)))
    assert violates(conn, "UPDATE cards SET ease = 1.29 WHERE id = %s", (card,))
    assert violates(conn, "UPDATE cards SET interval_days = 366 WHERE id = %s", (card,))
    assert violates(conn, "UPDATE cards SET interval_days = -1 WHERE id = %s", (card,))


def test_review_grade_must_be_known(conn):
    card = make_card(conn, make_deck(conn, make_user(conn)))
    query = (
        "INSERT INTO reviews (card_id, grade, was_new, ease_after, interval_after, local_date)"
        " VALUES (%s, %s, true, 2.5, 1, %s)"
    )
    assert not violates(conn, query, (card, "good", date(2026, 12, 1)))
    assert violates(conn, query, (card, "great", date(2026, 12, 1)))


def test_deleting_a_user_cascades_to_everything_they_own(conn):
    user = make_user(conn)
    card = make_card(conn, make_deck(conn, user))
    conn.execute(
        "INSERT INTO reviews (card_id, grade, was_new, ease_after, interval_after, local_date)"
        " VALUES (%s, 'good', true, 2.5, 1, '2026-12-01')",
        (card,),
    )
    conn.execute(
        "INSERT INTO ai_generations (user_id, input_chars, status) VALUES (%s, 60, 'ok')", (user,)
    )

    conn.execute("DELETE FROM users WHERE id = %s", (user,))

    for table in ("decks", "cards", "reviews", "ai_generations"):
        query = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
        assert conn.execute(query).fetchone()["n"] == 0, table


def test_each_test_starts_with_an_empty_database(conn):
    # Earlier tests inserted users; the rollback fixture must have removed them.
    assert conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0
