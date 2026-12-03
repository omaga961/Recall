"""Found on attack day (P15): PostgreSQL TEXT cannot store a NUL byte, so any form field or
query parameter containing one crashed the request with a 500 (psycopg.DataError). Now every
request carrying a NUL is refused up front with a clear 400, before any code sees it."""

import pytest

from tests.helpers import csrf_token, make_deck, register, user_id


@pytest.fixture
def sara(client, conn):
    register(client)
    return client, make_deck(conn, user_id(conn), "Biology")


def count(conn, table):
    from psycopg import sql

    query = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
    return conn.execute(query).fetchone()["n"]


def test_deck_name_with_nul_is_400_not_500(sara, conn):
    client, _ = sara
    r = client.post(
        "/decks", data={"name": "nul\x00byte", "csrf_token": csrf_token(client, "/decks")}
    )
    assert r.status_code == 400
    assert "invisible" in r.text
    assert count(conn, "decks") == 1  # only the fixture's deck


def test_card_text_with_nul_is_400(sara, conn):
    client, deck = sara
    r = client.post(
        f"/decks/{deck}/cards",
        data={"front": "Q\x00", "back": "A", "csrf_token": csrf_token(client, f"/decks/{deck}")},
    )
    assert r.status_code == 400
    assert count(conn, "cards") == 0


def test_search_with_nul_is_400(sara):
    client, deck = sara
    assert client.get(f"/decks/{deck}", params={"q": "a\x00b"}).status_code == 400


def test_login_with_nul_is_400_and_records_nothing(client, conn):
    r = client.post(
        "/login",
        data={"email": "a\x00@example.com", "password": "x", "csrf_token": csrf_token(client)},
    )
    assert r.status_code == 400
    assert count(conn, "login_attempts") == 0


def test_api_answers_with_the_json_envelope(sara):
    client, _ = sara
    r = client.get("/api/stats/daily", params={"days": "3\x00"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_characters"


def test_ordinary_unicode_is_untouched(sara, conn):
    client, _ = sara
    name = "ما هو 💧 — naïve “quotes”"
    data = {"name": name, "csrf_token": csrf_token(client, "/decks")}
    r = client.post("/decks", data=data, follow_redirects=False)
    assert r.status_code == 303
    assert (
        conn.execute("SELECT count(*) AS n FROM decks WHERE name = %s", (name,)).fetchone()["n"]
        == 1
    )
