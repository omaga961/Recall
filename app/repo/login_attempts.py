from datetime import datetime

from psycopg import Connection


def recent_failures(conn: Connection, email: str, since: datetime) -> int:
    """Failed attempts for `email` after `since` that came after its most recent success.

    A successful login wipes the slate: earlier failures stop counting.
    """
    row = conn.execute(
        """
        SELECT count(*) AS failures
        FROM login_attempts
        WHERE email = %(email)s
          AND NOT succeeded
          AND attempted_at > %(since)s
          AND attempted_at > COALESCE(
                (SELECT max(attempted_at) FROM login_attempts
                 WHERE email = %(email)s AND succeeded),
                '-infinity'::timestamptz)
        """,
        {"email": email, "since": since},
    ).fetchone()
    return row["failures"]


def record(conn: Connection, email: str, succeeded: bool, at: datetime) -> None:
    conn.execute(
        "INSERT INTO login_attempts (email, succeeded, attempted_at) VALUES (%s, %s, %s)",
        (email, succeeded, at),
    )


def prune(conn: Connection, before: datetime) -> None:
    """Delete attempts too old to matter, so the table doesn't grow forever."""
    conn.execute("DELETE FROM login_attempts WHERE attempted_at < %s", (before,))
