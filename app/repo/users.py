from typing import Any

from psycopg import Connection


def get_by_id(conn: Connection, user_id: int) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT id, email, password_hash, timezone, new_cards_per_day, created_at"
        " FROM users WHERE id = %s",
        (user_id,),
    ).fetchone()


def get_by_email(conn: Connection, email: str) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT id, email, password_hash, timezone, new_cards_per_day, created_at"
        " FROM users WHERE email = %s",
        (email,),
    ).fetchone()


def create(conn: Connection, email: str, password_hash: str, timezone: str) -> int:
    """Insert a user; raises psycopg.errors.UniqueViolation if the email is taken."""
    row = conn.execute(
        "INSERT INTO users (email, password_hash, timezone) VALUES (%s, %s, %s) RETURNING id",
        (email, password_hash, timezone),
    ).fetchone()
    return row["id"]


def set_password_hash(conn: Connection, user_id: int, password_hash: str) -> None:
    conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id))
