"""Card queries. Cards have no user_id column of their own: ownership is proven by joining to
decks and filtering on decks.user_id, in every query, including the writes."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from psycopg import Connection

from app.repo.decks import MAX_ID

PAGE_SIZE = 50


def like_pattern(search: str) -> str:
    """Turn user text into an ILIKE pattern that matches it LITERALLY, anywhere in the text.

    In LIKE, % means "any characters" and _ means "any one character". Searching for "100%"
    must find "100%", not everything starting with "100". So we escape \\, % and _ with a
    backslash (backslash first, or we'd double-escape our own escapes) and tell Postgres that
    backslash is the escape character (ESCAPE '\\' in the queries below). Decision D5.
    """
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def count_in_deck(conn: Connection, deck_id: int, user_id: int, search: str | None) -> int:
    row = conn.execute(
        r"""
        SELECT count(*) AS n
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %(deck_id)s AND d.user_id = %(user_id)s
          AND (%(pattern)s::text IS NULL
               OR c.front ILIKE %(pattern)s ESCAPE '\'
               OR c.back ILIKE %(pattern)s ESCAPE '\')
        """,
        _filter(deck_id, user_id, search),
    ).fetchone()
    return row["n"]


def list_page(
    conn: Connection, deck_id: int, user_id: int, search: str | None, page: int
) -> list[dict[str, Any]]:
    """One page of a deck's cards, newest first (so a card you just added is at the top)."""
    params = _filter(deck_id, user_id, search) | {
        "limit": PAGE_SIZE,
        "offset": (page - 1) * PAGE_SIZE,
    }
    return conn.execute(
        r"""
        SELECT c.id, c.front, c.back, c.hint, c.due_on
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %(deck_id)s AND d.user_id = %(user_id)s
          AND (%(pattern)s::text IS NULL
               OR c.front ILIKE %(pattern)s ESCAPE '\'
               OR c.back ILIKE %(pattern)s ESCAPE '\')
        ORDER BY c.created_at DESC, c.id DESC
        LIMIT %(limit)s OFFSET %(offset)s
        """,
        params,
    ).fetchall()


def _filter(deck_id: int, user_id: int, search: str | None) -> dict[str, Any]:
    return {
        "deck_id": deck_id,
        "user_id": user_id,
        "pattern": like_pattern(search) if search else None,
    }


def get_owned(conn: Connection, card_id: int, user_id: int) -> dict[str, Any] | None:
    """A card with its deck's name, only if the deck belongs to user_id."""
    if not 0 < card_id <= MAX_ID:
        return None
    return conn.execute(
        """
        SELECT c.*, d.name AS deck_name
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.id = %s AND d.user_id = %s
        """,
        (card_id, user_id),
    ).fetchone()


def create(
    conn: Connection, deck_id: int, user_id: int, front: str, back: str, hint: str | None
) -> int | None:
    """Insert a card into the user's deck; None if the deck isn't theirs.

    INSERT … SELECT … WHERE: the ownership check is part of the insert itself, so this
    function is safe even if a caller forgot to check the deck first. Scheduling columns are
    left out on purpose; their defaults live in the table definition (F3).
    """
    row = conn.execute(
        """
        INSERT INTO cards (deck_id, front, back, hint)
        SELECT d.id, %(front)s, %(back)s, %(hint)s
        FROM decks d
        WHERE d.id = %(deck_id)s AND d.user_id = %(user_id)s
        RETURNING id
        """,
        {"deck_id": deck_id, "user_id": user_id, "front": front, "back": back, "hint": hint},
    ).fetchone()
    return row["id"] if row else None


def update_text(
    conn: Connection, card_id: int, user_id: int, front: str, back: str, hint: str | None
) -> bool:
    """Change a card's text only. The schedule (ease, interval, due date, version) is left
    exactly as it was: fixing a typo must not reset your progress (F3)."""
    cursor = conn.execute(
        """
        UPDATE cards c
        SET front = %(front)s, back = %(back)s, hint = %(hint)s, updated_at = now()
        FROM decks d
        WHERE c.id = %(card_id)s AND d.id = c.deck_id AND d.user_id = %(user_id)s
        """,
        {"card_id": card_id, "user_id": user_id, "front": front, "back": back, "hint": hint},
    )
    return cursor.rowcount == 1


def delete(conn: Connection, card_id: int, user_id: int) -> int | None:
    """Delete the card (its reviews cascade). Returns its deck id, or None if not theirs."""
    row = conn.execute(
        """
        DELETE FROM cards c
        USING decks d
        WHERE c.id = %s AND d.id = c.deck_id AND d.user_id = %s
        RETURNING c.deck_id
        """,
        (card_id, user_id),
    ).fetchone()
    return row["deck_id"] if row else None


# ---- Studying ---------------------------------------------------------------------------------


def due_for_review(
    conn: Connection, deck_id: int, user_id: int, today: date
) -> list[dict[str, Any]]:
    """Cards already studied that are due on or before the user's today, oldest due first.
    (`<=`, not `<`: a card due today is due now.)"""
    return conn.execute(
        """
        SELECT c.id, c.version, c.front, c.back, c.hint,
               c.ease, c.interval_days, c.repetitions, c.lapses, c.due_on
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %(deck_id)s AND d.user_id = %(user_id)s
          AND c.due_on <= %(today)s
        ORDER BY c.due_on, c.id
        """,
        {"deck_id": deck_id, "user_id": user_id, "today": today},
    ).fetchall()


def new_for_study(
    conn: Connection, deck_id: int, user_id: int, daily_limit: int, today: date
) -> list[dict[str, Any]]:
    """Never-studied cards (due_on IS NULL), oldest first, up to what's left of the user's
    daily allowance of new cards.

    The allowance is per user across ALL decks (D3): the subquery counts first-ever reviews
    made today in any of this user's decks. GREATEST(0, …) keeps LIMIT from going negative
    if the user lowered their limit after studying.
    """
    return conn.execute(
        """
        SELECT c.id, c.version, c.front, c.back, c.hint,
               c.ease, c.interval_days, c.repetitions, c.lapses, c.due_on
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %(deck_id)s AND d.user_id = %(user_id)s
          AND c.due_on IS NULL
        ORDER BY c.created_at, c.id
        LIMIT GREATEST(0, %(daily_limit)s - (
            SELECT count(*)
            FROM reviews r
            JOIN cards rc ON rc.id = r.card_id
            JOIN decks rd ON rd.id = rc.deck_id
            WHERE rd.user_id = %(user_id)s AND r.was_new AND r.local_date = %(today)s
        ))
        """,
        {"deck_id": deck_id, "user_id": user_id, "daily_limit": daily_limit, "today": today},
    ).fetchall()


def next_due_on(conn: Connection, deck_id: int, user_id: int, today: date) -> date | None:
    """The earliest future due date in the deck, for "Next card due in 3 days"."""
    row = conn.execute(
        """
        SELECT min(c.due_on) AS next_due
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %s AND d.user_id = %s AND c.due_on > %s
        """,
        (deck_id, user_id, today),
    ).fetchone()
    return row["next_due"]


def lock_for_review(conn: Connection, card_id: int, user_id: int) -> dict[str, Any] | None:
    """Load a card the user owns and LOCK its row until the transaction ends.

    FOR UPDATE makes a second request for the same card (a double-click, another tab) wait
    here until the first one commits. It then reads the bumped version and gets a 409,
    instead of both requests reviewing the same old state.
    """
    if not 0 < card_id <= MAX_ID:
        return None
    return conn.execute(
        """
        SELECT c.id, c.version, c.ease, c.interval_days, c.repetitions, c.lapses, c.due_on,
               u.timezone
        FROM cards c
        JOIN decks d ON d.id = c.deck_id
        JOIN users u ON u.id = d.user_id
        WHERE c.id = %s AND d.user_id = %s
        FOR UPDATE OF c
        """,
        (card_id, user_id),
    ).fetchone()


def apply_review(
    conn: Connection,
    card_id: int,
    expected_version: int,
    *,
    ease: Decimal,
    interval_days: int,
    repetitions: int,
    lapses: int,
    due_on: date,
    now: datetime,
) -> dict[str, Any] | None:
    """Save the scheduler's result and bump the version. The `version = expected` condition
    is a second guard (optimistic locking): if anything changed the row, nothing is updated."""
    return conn.execute(
        """
        UPDATE cards
        SET ease = %(ease)s, interval_days = %(interval_days)s, repetitions = %(repetitions)s,
            lapses = %(lapses)s, due_on = %(due_on)s, version = version + 1, updated_at = %(now)s
        WHERE id = %(card_id)s AND version = %(expected_version)s
        RETURNING id, version, ease, interval_days, repetitions, lapses, due_on
        """,
        {
            "card_id": card_id,
            "expected_version": expected_version,
            "ease": ease,
            "interval_days": interval_days,
            "repetitions": repetitions,
            "lapses": lapses,
            "due_on": due_on,
            "now": now,
        },
    ).fetchone()


def fronts_in_deck(conn: Connection, deck_id: int, user_id: int) -> set[str]:
    """Every card front in the deck, lower-cased, for duplicate checks."""
    rows = conn.execute(
        """
        SELECT lower(c.front) AS front
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %s AND d.user_id = %s
        """,
        (deck_id, user_id),
    ).fetchall()
    return {row["front"] for row in rows}


def all_in_deck(conn: Connection, deck_id: int, user_id: int) -> list[tuple[str, str, str | None]]:
    """Every card's text, oldest first, for CSV export."""
    rows = conn.execute(
        """
        SELECT c.front, c.back, c.hint
        FROM cards c JOIN decks d ON d.id = c.deck_id
        WHERE c.deck_id = %s AND d.user_id = %s
        ORDER BY c.created_at, c.id
        """,
        (deck_id, user_id),
    ).fetchall()
    return [(r["front"], r["back"], r["hint"]) for r in rows]
