"""The shared dictionary cache. Not per user: dictionary data is public, so one lookup by
anyone saves the external API a call for everyone."""

from datetime import datetime
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb


def get_fresh(conn: Connection, word: str, newer_than: datetime) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT payload FROM dictionary_cache WHERE word = %s AND fetched_at > %s",
        (word, newer_than),
    ).fetchone()
    return row["payload"] if row else None


def save(conn: Connection, word: str, payload: dict[str, Any], fetched_at: datetime) -> None:
    # Insert, or refresh an expired entry for the same word.
    conn.execute(
        """
        INSERT INTO dictionary_cache (word, payload, fetched_at) VALUES (%s, %s, %s)
        ON CONFLICT (word) DO UPDATE SET payload = EXCLUDED.payload,
                                         fetched_at = EXCLUDED.fetched_at
        """,
        (word, Jsonb(payload), fetched_at),
    )
