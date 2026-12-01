"""Deck queries. Every function takes the owner's user_id and filters by it, so a deck id
belonging to someone else behaves exactly like an id that doesn't exist."""

from datetime import date
from typing import Any

from psycopg import Connection

# Largest value a BIGINT column can hold. Ids above it can't exist, and passing one to
# Postgres would raise "out of range" (a 500) instead of a clean "not found".
MAX_ID = 2**63 - 1


def list_with_counts(conn: Connection, user_id: int, today: date) -> list[dict[str, Any]]:
    """All of a user's decks with total / due / new counts, in ONE query.

    LEFT JOIN keeps decks with no cards (their counts are 0). COUNT(c.id) counts only real
    cards, never the all-NULL row a LEFT JOIN produces for an empty deck. FILTER splits one
    pass over the cards into three counts, instead of one query per deck (the N+1 problem).
    """
    return conn.execute(
        """
        SELECT d.id, d.name, d.description,
               COUNT(c.id)                                     AS total,
               COUNT(c.id) FILTER (WHERE c.due_on <= %(today)s) AS due,
               COUNT(c.id) FILTER (WHERE c.due_on IS NULL)      AS new
        FROM decks d
        LEFT JOIN cards c ON c.deck_id = d.id
        WHERE d.user_id = %(user_id)s
        GROUP BY d.id
        ORDER BY lower(d.name), d.id
        """,
        {"user_id": user_id, "today": today},
    ).fetchall()


def get_with_counts(
    conn: Connection, deck_id: int, user_id: int, today: date
) -> dict[str, Any] | None:
    if not 0 < deck_id <= MAX_ID:
        return None
    return conn.execute(
        """
        SELECT d.id, d.name, d.description,
               COUNT(c.id)                                     AS total,
               COUNT(c.id) FILTER (WHERE c.due_on <= %(today)s) AS due,
               COUNT(c.id) FILTER (WHERE c.due_on IS NULL)      AS new
        FROM decks d
        LEFT JOIN cards c ON c.deck_id = d.id
        WHERE d.id = %(deck_id)s AND d.user_id = %(user_id)s
        GROUP BY d.id
        """,
        {"deck_id": deck_id, "user_id": user_id, "today": today},
    ).fetchone()


def create(conn: Connection, user_id: int, name: str, description: str) -> int:
    """Raises psycopg.errors.UniqueViolation if the user already has a deck with this name."""
    row = conn.execute(
        "INSERT INTO decks (user_id, name, description) VALUES (%s, %s, %s) RETURNING id",
        (user_id, name, description),
    ).fetchone()
    return row["id"]


def update(conn: Connection, deck_id: int, user_id: int, name: str, description: str) -> bool:
    """True if the deck existed (and belonged to the user). May raise UniqueViolation."""
    cursor = conn.execute(
        "UPDATE decks SET name = %s, description = %s WHERE id = %s AND user_id = %s",
        (name, description, deck_id, user_id),
    )
    return cursor.rowcount == 1


def delete(conn: Connection, deck_id: int, user_id: int) -> bool:
    """Deletes the deck; its cards and their reviews go with it (ON DELETE CASCADE)."""
    cursor = conn.execute("DELETE FROM decks WHERE id = %s AND user_id = %s", (deck_id, user_id))
    return cursor.rowcount == 1


def get_owned(conn: Connection, deck_id: int, user_id: int) -> dict[str, Any] | None:
    """Just the deck's id and name (no counts), when only ownership matters."""
    if not 0 < deck_id <= MAX_ID:
        return None
    return conn.execute(
        "SELECT id, name FROM decks WHERE id = %s AND user_id = %s", (deck_id, user_id)
    ).fetchone()
