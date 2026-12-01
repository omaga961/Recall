"""The review log: one append-only row per grade pressed."""

from datetime import date, datetime
from decimal import Decimal

from psycopg import Connection


def insert(
    conn: Connection,
    *,
    card_id: int,
    grade: str,
    was_new: bool,
    ease_after: Decimal,
    interval_after: int,
    reviewed_at: datetime,
    local_date: date,
) -> None:
    conn.execute(
        """
        INSERT INTO reviews
            (card_id, grade, was_new, ease_after, interval_after, reviewed_at, local_date)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (card_id, grade, was_new, ease_after, interval_after, reviewed_at, local_date),
    )
