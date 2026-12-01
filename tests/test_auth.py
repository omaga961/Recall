"""Accounts (spec F1) and the session/lock-out rows of §15."""

import dataclasses
import logging

import pytest
from argon2 import PasswordHasher
from fastapi import Depends

import app.main as main_module
from app.main import create_app
from app.security import require_api_user
from tests.helpers import PASSWORD, csrf_token, login, logout, register

ARABIC_EMOJI_PASSWORD = "كلمة السر 🔐🔑 آمنة"


def user_row(conn, email="sara@example.com"):
    return conn.execute("SELECT * FROM users WHERE email = %s", (email,)).fetchone()


# --- Register ------------------------------------------------------------------------------


def test_register_creates_account_logs_in_and_redirects(client, conn):
    response = register(client, email="  Sara@Example.COM ")

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    row = user_row(conn)  # email was trimmed and lower-cased
    assert row["timezone"] == "Asia/Beirut"
    assert row["password_hash"].startswith("$argon2id$")
    assert PASSWORD not in row["password_hash"]
    dashboard = client.get("/dashboard", follow_redirects=False)
    assert dashboard.status_code == 200  # logged in straight after registering
    assert "due today" in dashboard.text


def test_duplicate_email_in_a_different_case_is_rejected(client, make_client, conn):
    register(client)
    other = make_client()
    other.cookies.clear()
    response = register(other, email="SARA@example.com")
    assert response.status_code == 400
    assert "already exists" in response.text
    assert conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 1


@pytest.mark.parametrize(
    ("password", "ok"),
    [("x" * 9, False), ("x" * 10, True), ("x" * 128, True), ("x" * 129, False)],
    ids=["9-chars", "10-chars", "128-chars", "129-chars"],
)
def test_password_length_rules(client, password, ok):
    response = register(client, password=password)
    assert response.status_code == (303 if ok else 400)


def test_password_with_arabic_and_emoji_works(client, make_client):
    assert register(client, password=ARABIC_EMOJI_PASSWORD).status_code == 303
    fresh = make_client()
    fresh.cookies.clear()
    assert login(fresh, password=ARABIC_EMOJI_PASSWORD).status_code == 303


def test_password_confirmation_must_match(client):
    response = register(client, confirm=PASSWORD + "!")
    assert response.status_code == 400
    assert "don&#39;t match" in response.text


def test_fake_timezone_is_rejected(client):
    response = register(client, timezone="Mars/Olympus")
    assert response.status_code == 400
    assert "Choose a time zone" in response.text


def test_failed_register_keeps_input_but_never_echoes_the_password(client):
    response = register(
        client, email="not-an-email", password="Secr3t-pass-word!", timezone="Europe/Paris"
    )
    assert response.status_code == 400
    assert 'value="not-an-email"' in response.text
    assert '<option value="Europe/Paris" selected>' in response.text
    assert "Secr3t-pass-word!" not in response.text


def test_register_page_redirects_when_already_logged_in(client):
    register(client)
    for path in ("/register", "/login", "/"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"] == "/dashboard"


# --- Log in ----------------------------------------------------------------------------------


@pytest.fixture
def registered(client, make_client):
    """Sara has an account; returns a fresh, logged-out browser."""
    register(client)
    fresh = make_client()
    fresh.cookies.clear()
    return fresh


def test_login_succeeds_with_any_email_casing(registered):
    response = login(registered, email=" SARA@example.com")
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert registered.get("/dashboard", follow_redirects=False).status_code == 200


def test_wrong_password_and_unknown_email_look_identical(registered):
    wrong_password = login(registered, password="not the right one")
    unknown_email = login(registered, email="nobody@example.com")
    assert wrong_password.status_code == unknown_email.status_code == 400
    for response in (wrong_password, unknown_email):
        assert "Email or password is incorrect." in response.text


def test_sixth_attempt_is_locked_out_even_with_the_right_password(registered, conn):
    for _ in range(5):
        assert login(registered, password="wrong password!").status_code == 400
    response = login(registered)  # correct password, but locked
    assert response.status_code == 429
    assert "15 minutes" in response.text
    # Locked attempts are not recorded, so the lock can't be extended forever.
    n = conn.execute("SELECT count(*) AS n FROM login_attempts").fetchone()["n"]
    assert n == 5


def test_lock_lifts_after_15_minutes(registered, clock):
    for _ in range(5):
        login(registered, password="wrong password!")
    clock.advance(minutes=14, seconds=59)
    assert login(registered).status_code == 429
    clock.advance(seconds=2)
    assert login(registered).status_code == 303


def test_unknown_emails_are_locked_out_too(registered):
    for _ in range(5):
        login(registered, email="ghost@example.com")
    assert login(registered, email="ghost@example.com").status_code == 429


def test_successful_login_resets_the_failure_count(registered, make_client):
    for _ in range(4):
        login(registered, password="wrong password!")
    assert login(registered).status_code == 303
    other = make_client()
    other.cookies.clear()
    for _ in range(4):
        login(other, password="wrong password!")
    assert login(other).status_code == 303  # only 4 failures since the last success


def test_login_rotates_the_session_and_csrf_token(registered):
    before = csrf_token(registered, "/login")
    login(registered)
    after = csrf_token(registered, "/dashboard")
    assert before != after


def test_outdated_password_hash_is_upgraded_on_login(registered, conn):
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    conn.execute("UPDATE users SET password_hash = %s", (weak,))
    assert login(registered).status_code == 303
    assert user_row(conn)["password_hash"] != weak


# --- Sessions, log out, protected pages -------------------------------------------------------


def test_protected_page_redirects_to_login_when_logged_out(client):
    response = client.get("/dashboard", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_logout_clears_the_session(client):
    register(client)
    response = logout(client)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    assert "logged out" in client.get("/").text


def test_logout_is_post_only(client):
    assert client.get("/logout").status_code == 405


def test_private_pages_are_not_cached(client):
    assert "cache-control" not in client.get("/").headers  # public page
    register(client)
    assert client.get("/dashboard").headers["cache-control"] == "no-store"


def test_deleted_user_is_logged_out(client, conn):
    register(client)
    conn.execute("DELETE FROM users")
    assert client.get("/dashboard", follow_redirects=False).status_code == 303


def test_session_cookie_flags(client):
    response = register(client)
    cookie = response.headers["set-cookie"].lower()
    assert "recall_session=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "secure" not in cookie  # plain HTTP is fine in development


def test_session_cookie_is_secure_in_production(make_client, monkeypatch):
    production = dataclasses.replace(
        main_module.settings, app_env="production", secret_key="k" * 48
    )
    monkeypatch.setattr(main_module, "settings", production)
    web = make_client(create_app())
    response = web.get("/login")
    assert "secure" in response.headers["set-cookie"].lower()


def test_session_cookie_holds_no_email(client):
    register(client)
    assert "sara" not in client.cookies.get("recall_session", "")


def test_api_routes_answer_401_json_when_logged_out(make_client):
    api_app = create_app()

    @api_app.get("/api/whoami")
    def whoami(user=Depends(require_api_user)):
        return {"id": user["id"]}

    response = make_client(api_app).get("/api/whoami", follow_redirects=False)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_passwords_never_reach_the_logs(client, caplog):
    with caplog.at_level(logging.DEBUG):
        register(client)
        login(client, password="wrong password!")
    for record in caplog.records:
        message = record.getMessage()
        assert PASSWORD not in message
        assert "wrong password!" not in message


def test_login_starts_a_clean_session():
    # Unit-level on purpose: in the app, fetching the login form already consumes pending
    # flashes, so no HTTP flow can leave stale data behind. This pins the guarantee itself.
    from starlette.requests import Request

    from app.sessions import start_user_session

    request = Request(
        {"type": "http", "session": {"user_id": 99, "csrf_token": "old", "flashes": ["x"]}}
    )
    start_user_session(request, 7)

    assert set(request.session) == {"user_id", "csrf_token"}
    assert request.session["user_id"] == 7
    assert request.session["csrf_token"] != "old"


def test_unknown_email_still_pays_for_a_password_check(registered, monkeypatch):
    # Without this, "no such account" would answer measurably faster than "wrong password",
    # and response timing would reveal which emails are registered.
    import app.security as security

    calls = []
    real_verify = security.verify_password

    def spy(password_hash, password):
        calls.append(password_hash)
        return real_verify(password_hash, password)

    monkeypatch.setattr(security, "verify_password", spy)
    login(registered, email="nobody@example.com")
    assert len(calls) == 1
