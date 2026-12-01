"""The study session API (spec F4): the queue and the review endpoint."""

from datetime import UTC, date, datetime

import pytest

from app.db import get_conn
from app.main import app
from app.scheduler import CardState, preview
from tests.helpers import CountingConnection, csrf_token, make_card, make_deck, register, user_id

TODAY = date(2026, 12, 1)  # the fake clock's date (12:00 UTC = 14:00 in Beirut)


@pytest.fixture
def sara(client, conn):
    register(client)  # Asia/Beirut, 20 new cards per day
    return client, user_id(conn)


def queue(client, deck_id):
    return client.get(f"/api/decks/{deck_id}/queue")


def review(client, card_id, grade="good", version=1, token=None):
    token = token or csrf_token(client, "/dashboard")
    return client.post(
        f"/api/cards/{card_id}/review",
        json={"grade": grade, "card_version": version},
        headers={"X-CSRF-Token": token},
    )


def card(conn, card_id):
    return conn.execute("SELECT * FROM cards WHERE id = %s", (card_id,)).fetchone()


def review_rows(conn):
    return conn.execute("SELECT * FROM reviews ORDER BY id").fetchall()


# --- The queue ---------------------------------------------------------------------------


def test_queue_has_due_cards_oldest_first_then_new_cards(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    due_today = make_card(conn, deck, "due today", due_on=TODAY)
    overdue = make_card(conn, deck, "overdue", due_on=date(2026, 11, 25))
    make_card(conn, deck, "tomorrow", due_on=date(2026, 12, 2))
    new_first = make_card(conn, deck, "new 1")
    new_second = make_card(conn, deck, "new 2")
    other_deck = make_deck(conn, owner, "Other")
    make_card(conn, other_deck, "other deck", due_on=TODAY)

    response = queue(client, deck)
    assert response.status_code == 200
    data = response.json()
    assert [c["id"] for c in data["cards"]] == [overdue, due_today, new_first, new_second]
    assert data["counts"] == {"due": 2, "new": 2}
    assert data["today"] == "2026-12-01"
    assert data["deck"] == {"id": deck, "name": "Biology"}
    assert [c["is_new"] for c in data["cards"]] == [False, False, True, True]


def test_queue_previews_come_from_the_real_scheduler(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    card_id = make_card(conn, deck, due_on=TODAY)
    conn.execute(
        "UPDATE cards SET ease = 2.5, interval_days = 6, repetitions = 2 WHERE id = %s", (card_id,)
    )
    (item,) = queue(client, deck).json()["cards"]
    expected = preview(CardState(ease=2.5, interval_days=6, repetitions=2, lapses=0))
    assert item["preview"] == expected == {"again": 1, "hard": 14, "good": 15, "easy": 16}


def test_new_cards_are_limited_per_user_across_all_decks(sara, conn):
    client, owner = sara
    conn.execute("UPDATE users SET new_cards_per_day = 3 WHERE id = %s", (owner,))
    deck = make_deck(conn, owner)
    for i in range(5):
        make_card(conn, deck, f"new {i}")
    assert queue(client, deck).json()["counts"]["new"] == 3

    # Two first-ever reviews today in ANOTHER deck use up two of today's three new cards.
    other = make_deck(conn, owner, "Other")
    for _ in range(2):
        review(client, make_card(conn, other), "good")
    assert queue(client, deck).json()["counts"]["new"] == 1


def test_new_card_limit_of_zero_and_a_lowered_limit(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    for _ in range(3):
        review(client, make_card(conn, deck), "good")  # 3 new cards introduced today
    make_card(conn, deck)
    conn.execute("UPDATE users SET new_cards_per_day = 1 WHERE id = %s", (owner,))
    assert queue(client, deck).json()["counts"]["new"] == 0  # 1 − 3 is floored at 0


def test_queue_follows_each_users_own_today(client, make_client, conn, clock):
    register(client, email="beirut@example.com", timezone="Asia/Beirut")
    la = make_client()
    la.cookies.clear()
    register(la, email="la@example.com", timezone="America/Los_Angeles")
    beirut_deck = make_deck(conn, user_id(conn, "beirut@example.com"))
    la_deck = make_deck(conn, user_id(conn, "la@example.com"))
    make_card(conn, beirut_deck, due_on=date(2026, 11, 19))
    make_card(conn, la_deck, due_on=date(2026, 11, 19))

    clock.now = datetime(2026, 11, 18, 23, 30, tzinfo=UTC)
    assert queue(client, beirut_deck).json()["counts"]["due"] == 1  # 01:30 on the 19th
    assert queue(la, la_deck).json()["counts"]["due"] == 0  # 15:30 on the 18th


def test_empty_queue_says_when_the_next_card_is_due(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    make_card(conn, deck, due_on=date(2026, 12, 4))
    data = queue(client, deck).json()
    assert data["cards"] == []
    assert data["next_due_on"] == "2026-12-04"


def test_queue_stays_within_the_query_budget(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    for _ in range(10):
        make_card(conn, deck, due_on=TODAY)
        make_card(conn, deck)
    counter = CountingConnection(conn)
    app.dependency_overrides[get_conn] = lambda: counter
    assert queue(client, deck).status_code == 200
    assert counter.count == 4  # user, deck, due cards, new cards


# --- Reviewing ---------------------------------------------------------------------------


def test_reviewing_a_new_card_updates_it_and_logs_the_review(sara, conn, clock):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))

    response = review(client, card_id, "good", version=1)

    assert response.status_code == 200
    assert response.json() == {
        "id": card_id,
        "version": 2,
        "ease": 2.5,
        "interval_days": 1,
        "repetitions": 1,
        "due_on": "2026-12-02",
        "preview": {"again": 1, "hard": 6, "good": 6, "easy": 6},
    }
    saved = card(conn, card_id)
    assert (saved["version"], saved["repetitions"], saved["due_on"]) == (2, 1, date(2026, 12, 2))

    (log,) = review_rows(conn)
    assert (log["card_id"], log["grade"], log["was_new"]) == (card_id, "good", True)
    assert (float(log["ease_after"]), log["interval_after"]) == (2.5, 1)
    assert log["reviewed_at"] == clock.now
    assert log["local_date"] == TODAY


def test_second_review_is_not_new(sara, conn):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    review(client, card_id, "good", version=1)
    review(client, card_id, "good", version=2)
    assert [r["was_new"] for r in review_rows(conn)] == [True, False]
    assert card(conn, card_id)["interval_days"] == 6  # worked example row 2


def test_again_schedules_for_tomorrow(sara, conn):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner), due_on=TODAY)
    conn.execute("UPDATE cards SET interval_days = 6, repetitions = 2 WHERE id = %s", (card_id,))
    data = review(client, card_id, "again").json()
    assert (data["interval_days"], data["repetitions"], data["due_on"]) == (1, 0, "2026-12-02")
    assert card(conn, card_id)["lapses"] == 1


def test_review_at_0030_in_beirut_counts_toward_that_local_day(sara, conn, clock):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    clock.now = datetime(2026, 11, 18, 22, 30, tzinfo=UTC)  # 00:30 on the 19th in Beirut
    review(client, card_id)
    assert review_rows(conn)[0]["local_date"] == date(2026, 11, 19)
    assert card(conn, card_id)["due_on"] == date(2026, 11, 20)


def test_stale_version_is_rejected_with_409(sara, conn):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    conn.execute("UPDATE cards SET version = 5 WHERE id = %s", (card_id,))
    response = review(client, card_id, version=4)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stale_version"
    assert review_rows(conn) == []
    assert card(conn, card_id)["version"] == 5


def test_double_click_creates_exactly_one_review(sara, conn):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    token = csrf_token(client, "/dashboard")
    first = review(client, card_id, version=1, token=token)
    second = review(client, card_id, version=1, token=token)  # same version: a double-click
    assert (first.status_code, second.status_code) == (200, 409)
    assert len(review_rows(conn)) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"grade": "great", "card_version": 1},
        {"grade": "GOOD", "card_version": 1},
        {"grade": "good"},
        {"grade": "good", "card_version": "1"},
        {"grade": "good", "card_version": True},
        {},
    ],
    ids=["unknown", "uppercase", "no-version", "string-version", "bool-version", "empty"],
)
def test_bad_review_bodies_are_400(sara, conn, body):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    response = client.post(
        f"/api/cards/{card_id}/review",
        json=body,
        headers={"X-CSRF-Token": csrf_token(client, "/dashboard")},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert review_rows(conn) == []


def test_unknown_card_is_404(sara):
    client, _ = sara
    assert review(client, 424242).status_code == 404
    assert review(client, 99999999999999999999).status_code == 404


def test_review_without_csrf_header_is_403(sara, conn):
    client, owner = sara
    card_id = make_card(conn, make_deck(conn, owner))
    csrf_token(client, "/dashboard")
    response = client.post(
        f"/api/cards/{card_id}/review", json={"grade": "good", "card_version": 1}
    )
    assert response.status_code == 403
    assert review_rows(conn) == []


def test_api_answers_401_json_when_logged_out(client, conn):
    deck = make_deck(
        conn,
        conn.execute(
            "INSERT INTO users (email, password_hash) VALUES ('x@example.com', 'x') RETURNING id"
        ).fetchone()["id"],
    )
    response = queue(client, deck)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_unknown_deck_queue_is_404(sara):
    client, _ = sara
    assert queue(client, 424242).status_code == 404


# --- The study page ---------------------------------------------------------------------------


def test_study_page_is_a_shell_for_the_javascript(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner, "<b>Bio</b>")
    page = client.get(f"/decks/{deck}/study")
    assert page.status_code == 200
    assert f'data-deck-id="{deck}"' in page.text
    assert '<script src="/static/js/study.js" defer></script>' in page.text
    assert "&lt;b&gt;Bio&lt;/b&gt;" in page.text


def test_study_js_never_uses_innerhtml():
    from pathlib import Path

    source = (Path(__file__).parent.parent / "app" / "static" / "js" / "study.js").read_text()
    assert "innerHTML" not in source.replace("never innerHTML", "")
    assert "textContent" in source


# --- Concurrency: two connections at once (committed data, cleaned up afterwards) -----------


@pytest.fixture
def committed_card(test_db_url):
    import psycopg

    with psycopg.connect(test_db_url, autocommit=True) as c:
        uid = c.execute(
            "INSERT INTO users (email, password_hash) VALUES ('lock@example.com', 'x') RETURNING id"
        ).fetchone()[0]
        deck = c.execute(
            "INSERT INTO decks (user_id, name) VALUES (%s, 'Locks') RETURNING id", (uid,)
        ).fetchone()[0]
        card_id = c.execute(
            "INSERT INTO cards (deck_id, front, back) VALUES (%s, 'Q', 'A') RETURNING id", (deck,)
        ).fetchone()[0]
    try:
        yield uid, card_id
    finally:
        with psycopg.connect(test_db_url, autocommit=True) as c:
            c.execute("DELETE FROM users WHERE id = %s", (uid,))


def test_a_card_being_reviewed_is_locked_against_a_second_review(test_db_url, committed_card):
    """Tab 1 holds the card's row lock; tab 2 must wait (here: give up after 200 ms) instead
    of reading the same old version and reviewing it twice."""
    import psycopg
    from psycopg.rows import dict_row

    from app.repo import cards

    uid, card_id = committed_card
    with (
        psycopg.connect(test_db_url, row_factory=dict_row) as tab1,
        psycopg.connect(test_db_url, row_factory=dict_row) as tab2,
    ):
        assert cards.lock_for_review(tab1, card_id, uid) is not None  # transaction stays open
        tab2.execute("SET lock_timeout = '200ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            cards.lock_for_review(tab2, card_id, uid)
