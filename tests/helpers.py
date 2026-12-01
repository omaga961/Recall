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
