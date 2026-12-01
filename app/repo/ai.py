"""The ai_generations log: the daily quota and the cost report both read it."""

from datetime import datetime

from psycopg import Connection


def lock_user(conn: Connection, user_id: int) -> None:
    """Lock the user's row until this transaction ends.

    Two tabs generating at the same moment both reach this line; the second waits here until
    the first has inserted its row and committed, then counts that row too. Without the lock,
    both could count 9, both pass, and the user would get 11 generations.
    """
    conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))


def count_between(conn: Connection, user_id: int, start: datetime, end: datetime) -> int:
    """Generations in [start, end): one of the user's local days, expressed in UTC."""
    row = conn.execute(
        "SELECT count(*) AS n FROM ai_generations"
        " WHERE user_id = %s AND created_at >= %s AND created_at < %s",
        (user_id, start, end),
    ).fetchone()
    return row["n"]


def reserve(conn: Connection, user_id: int, input_chars: int, now: datetime) -> int:
    """Claim a slot BEFORE calling the model. It starts as 'error' and is updated once the
    call finishes, so a crash mid-call still counts against the quota (D2)."""
    row = conn.execute(
        "INSERT INTO ai_generations (user_id, input_chars, status, created_at)"
        " VALUES (%s, %s, 'error', %s) RETURNING id",
        (user_id, input_chars, now),
    ).fetchone()
    return row["id"]


def finish(
    conn: Connection,
    generation_id: int,
    *,
    status: str,
    cards_returned: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    conn.execute(
        """
        UPDATE ai_generations
        SET status = %s, cards_returned = %s, input_tokens = %s, output_tokens = %s
        WHERE id = %s
        """,
        (status, cards_returned, input_tokens, output_tokens, generation_id),
    )
