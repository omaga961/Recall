"""Helpers that act like a browser: fetch a page, read its CSRF token, submit its form."""

import re

from fastapi.testclient import TestClient
from httpx import Response

PASSWORD = "correct horse battery"  # 21 characters: valid under the 10–128 rule

_META_TOKEN = re.compile(r'<meta name="csrf-token" content="([^"]*)">')


def csrf_token(client: TestClient, path: str = "/login") -> str:
    """GET a page and return the CSRF token it embeds, like the browser would see it."""
    match = _META_TOKEN.search(client.get(path).text)
    assert match and match.group(1), f"no CSRF token on {path}"
    return match.group(1)


def post_form(client: TestClient, path: str, data: dict, token_from: str = "/login") -> Response:
    """Submit a form with a valid token, without following the redirect."""
    token = csrf_token(client, token_from)
    return client.post(path, data={**data, "csrf_token": token}, follow_redirects=False)


def register(
    client: TestClient,
    email: str = "sara@example.com",
    password: str = PASSWORD,
    timezone: str = "Asia/Beirut",
    confirm: str | None = None,
) -> Response:
    return post_form(
        client,
        "/register",
        {
            "email": email,
            "password": password,
            "password_confirm": password if confirm is None else confirm,
            "timezone": timezone,
        },
        token_from="/register",
    )


def login(
    client: TestClient, email: str = "sara@example.com", password: str = PASSWORD
) -> Response:
    return post_form(client, "/login", {"email": email, "password": password})


def logout(client: TestClient) -> Response:
    return post_form(client, "/logout", {}, token_from="/dashboard")


class CountingConnection:
    """Wraps a connection and counts execute() calls, to prove a page doesn't run N+1 queries.

    Everything else (transaction(), rollback(), ...) is passed straight through.
    """

    def __init__(self, conn) -> None:
        self._conn = conn
        self.count = 0

    def execute(self, *args, **kwargs):
        self.count += 1
        return self._conn.execute(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def user_id(conn, email: str = "sara@example.com") -> int:
    return conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()["id"]


def make_deck(conn, owner_id: int, name: str = "Biology", description: str = "") -> int:
    return conn.execute(
        "INSERT INTO decks (user_id, name, description) VALUES (%s, %s, %s) RETURNING id",
        (owner_id, name, description),
    ).fetchone()["id"]


def make_card(conn, deck_id: int, front: str = "Q", back: str = "A", due_on=None) -> int:
    return conn.execute(
        "INSERT INTO cards (deck_id, front, back, due_on) VALUES (%s, %s, %s, %s) RETURNING id",
        (deck_id, front, back, due_on),
    ).fetchone()["id"]


def make_review(conn, card_id: int, local_date, grade: str = "good", was_new: bool = False) -> None:
    conn.execute(
        "INSERT INTO reviews (card_id, grade, was_new, ease_after, interval_after, local_date)"
        " VALUES (%s, %s, %s, 2.5, 1, %s)",
        (card_id, grade, was_new, local_date),
    )
