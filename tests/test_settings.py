"""Settings (spec F9)."""

from datetime import UTC, datetime

import pytest
from psycopg import sql

from tests.helpers import PASSWORD, login, make_card, make_deck, post_form, register, user_id


@pytest.fixture
def sara(client, conn):
    register(client)
    return client, user_id(conn)


def save(client, **fields):
    return post_form(client, "/settings", fields, token_from="/settings")


def user_row(conn, uid):
    return conn.execute("SELECT * FROM users WHERE id = %s", (uid,)).fetchone()


def test_settings_page_shows_current_values_and_ai_usage(sara, conn):
    client, uid = sara
    conn.execute(
        "INSERT INTO ai_generations (user_id, input_chars, status, created_at)"
        " VALUES (%s, 60, 'ok', %s)",
        (uid, datetime(2026, 12, 1, 11, 0, tzinfo=UTC)),
    )
    page = client.get("/settings").text
    assert '<option value="Asia/Beirut" selected>' in page
    assert 'value="20"' in page
    assert "AI generations used today: 1 / 10" in page


def test_change_time_zone_and_new_cards_per_day(sara, conn):
    client, uid = sara
    response = save(client, action="preferences", timezone="Europe/Paris", new_cards_per_day="35")
    assert response.status_code == 303
    row = user_row(conn, uid)
    assert (row["timezone"], row["new_cards_per_day"]) == ("Europe/Paris", 35)
    assert "Preferences saved." in client.get("/settings").text


@pytest.mark.parametrize(
    ("timezone", "per_day", "field"),
    [
        ("Mars/Olympus", "20", "timezone"),
        ("Europe/Paris", "101", "new_cards_per_day"),
        ("Europe/Paris", "-1", "new_cards_per_day"),
        ("Europe/Paris", "abc", "new_cards_per_day"),
        ("Europe/Paris", "", "new_cards_per_day"),
    ],
)
def test_bad_preferences_are_rejected(sara, conn, timezone, per_day, field):
    client, uid = sara
    response = save(client, action="preferences", timezone=timezone, new_cards_per_day=per_day)
    assert response.status_code == 400
    assert f'id="f-{field}-error"' in response.text
    assert user_row(conn, uid)["timezone"] == "Asia/Beirut"


@pytest.mark.parametrize("per_day", ["0", "100"])
def test_limits_are_inclusive(sara, conn, per_day):
    client, uid = sara
    save(client, action="preferences", timezone="UTC", new_cards_per_day=per_day)
    assert user_row(conn, uid)["new_cards_per_day"] == int(per_day)


def test_change_password(sara, make_client):
    client, _ = sara
    new = "a brand new passphrase"
    response = save(
        client,
        action="password",
        current_password=PASSWORD,
        new_password=new,
        new_password_confirm=new,
    )
    assert response.status_code == 303
    assert client.get("/dashboard", follow_redirects=False).status_code == 200  # still logged in

    fresh = make_client()
    fresh.cookies.clear()
    assert login(fresh, password=PASSWORD).status_code == 400
    assert login(fresh, password=new).status_code == 303


@pytest.mark.parametrize(
    ("current", "new", "confirm", "field"),
    [
        (
            "wrong current pw",
            "a brand new passphrase",
            "a brand new passphrase",
            "current_password",
        ),
        (PASSWORD, "short", "short", "new_password"),
        (PASSWORD, "a brand new passphrase", "something else entirely", "new_password_confirm"),
    ],
)
def test_bad_password_changes_are_rejected(sara, conn, current, new, confirm, field):
    client, uid = sara
    before = user_row(conn, uid)["password_hash"]
    response = save(
        client,
        action="password",
        current_password=current,
        new_password=new,
        new_password_confirm=confirm,
    )
    assert response.status_code == 400
    assert f'id="f-{field}-error"' in response.text
    assert user_row(conn, uid)["password_hash"] == before
    assert new not in response.text and current not in response.text


def test_delete_account_needs_the_email(sara, conn):
    client, uid = sara
    response = save(client, action="delete_account", confirm_email="someone@else.com")
    assert response.status_code == 400
    assert user_row(conn, uid) is not None


def test_delete_account_removes_everything_and_logs_out(sara, conn):
    client, uid = sara
    deck = make_deck(conn, uid)
    make_card(conn, deck)
    response = save(client, action="delete_account", confirm_email="  SARA@example.com ")
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    for table in ("users", "decks", "cards"):
        query = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
        assert conn.execute(query).fetchone()["n"] == 0
    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    assert "were deleted" in client.get("/").text


def test_unknown_action_is_400(sara):
    client, _ = sara
    assert save(client, action="make_me_admin").status_code == 400


def test_settings_need_login(client):
    assert client.get("/settings", follow_redirects=False).status_code == 303
