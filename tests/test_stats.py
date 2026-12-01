"""Dashboard and stats (spec F5, and the §11 chart/streak time rules)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.db import get_conn
from app.main import app
from app.services.dashboard import retention_percent
from tests.helpers import (
    CountingConnection,
    csrf_token,
    make_card,
    make_deck,
    make_review,
    register,
    user_id,
)

TODAY = date(2026, 12, 1)  # the fake clock's local date in Beirut


@pytest.fixture
def sara(client, conn):
    register(client)
    owner = user_id(conn)
    return client, owner, make_deck(conn, owner, "Biology")


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=n)


def daily(client, days=30):
    return client.get("/api/stats/daily", params={"days": days})


# --- /api/stats/daily -------------------------------------------------------------------------


def test_daily_series_is_zero_filled_and_ends_today(sara, conn):
    client, _, deck = sara
    card = make_card(conn, deck)
    for _ in range(3):
        make_review(conn, card, TODAY)
    make_review(conn, card, days_ago(5))
    make_review(conn, card, days_ago(30))  # outside a 30-day window (today is day 1)

    data = daily(client).json()
    days = data["days"]
    assert len(days) == 30
    assert days[0]["date"] == days_ago(29).isoformat()
    assert days[-1] == {"date": "2026-12-01", "reviews": 3}
    by_date = {d["date"]: d["reviews"] for d in days}
    assert by_date[days_ago(5).isoformat()] == 1
    assert sum(by_date.values()) == 4  # all other days are present, with 0
    assert all(isinstance(d["reviews"], int) for d in days)


@pytest.mark.parametrize(("days", "status", "length"), [(1, 200, 1), (365, 200, 365)])
def test_daily_range_limits(sara, days, status, length):
    client, _, _ = sara
    response = daily(client, days)
    assert response.status_code == status
    assert len(response.json()["days"]) == length


@pytest.mark.parametrize("bad", [0, 366, -5, "abc"])
def test_daily_rejects_bad_ranges(sara, bad):
    client, _, _ = sara
    response = daily(client, bad)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


def test_daily_needs_login(client):
    assert daily(client).status_code == 401


def test_review_at_2330_utc_lands_on_beirut_next_day_in_the_chart(sara, conn, clock):
    client, _, deck = sara
    card = make_card(conn, deck)
    clock.now = datetime(2026, 11, 18, 23, 30, tzinfo=UTC)  # 01:30 on the 19th in Beirut
    client.post(
        f"/api/cards/{card}/review",
        json={"grade": "good", "card_version": 1},
        headers={"X-CSRF-Token": csrf_token(client, "/dashboard")},
    )
    days = {d["date"]: d["reviews"] for d in daily(client, 3).json()["days"]}
    assert days == {"2026-11-17": 0, "2026-11-18": 0, "2026-11-19": 1}


def test_stats_are_per_user(sara, conn, make_client):
    client, _, deck = sara
    make_review(conn, make_card(conn, deck), TODAY)

    other = make_client()
    other.cookies.clear()
    register(other, email="omar@example.com")
    assert sum(d["reviews"] for d in daily(other).json()["days"]) == 0
    assert (
        '0</p>\n    <p class="tile-label">reviews in the last 7 days'
        in other.get("/dashboard").text
    )


# --- Retention --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("good", "total", "expected"),
    [(17, 20, 85), (0, 20, 0), (20, 20, 100), (19, 19, None), (0, 0, None), (2, 3, None)],
)
def test_retention_percent(good, total, expected):
    assert retention_percent(good, total) == expected


def test_retention_counts_only_learned_cards_in_the_last_30_days(sara, conn):
    client, _, deck = sara
    card = make_card(conn, deck)
    for grade in ["good"] * 12 + ["easy"] * 5 + ["hard"] * 2 + ["again"]:
        make_review(conn, card, days_ago(3), grade)  # 20 reviews, 17 Good/Easy → 85%
    for _ in range(10):
        make_review(conn, card, days_ago(3), "again", was_new=True)  # new cards: ignored
        make_review(conn, card, days_ago(30), "again")  # too old: ignored

    page = client.get("/dashboard").text
    assert "85%" in page
    assert "of 20 reviews of learned cards" in page


def test_retention_needs_twenty_reviews(sara, conn):
    client, _, deck = sara
    card = make_card(conn, deck)
    for _ in range(19):
        make_review(conn, card, TODAY)
    page = client.get("/dashboard").text
    assert "Not enough data yet" in page
    assert "(19 so far)" in page


# --- Hardest cards ------------------------------------------------------------------------------


def test_hardest_cards_are_the_five_most_forgotten(sara, conn):
    client, _, deck = sara
    for n in range(1, 8):  # card "c1" has 1 Again ... "c7" has 7 Agains
        card = make_card(conn, deck, f"c{n}-front")
        for _ in range(n):
            make_review(conn, card, days_ago(1), "again")
    old = make_card(conn, deck, "forgotten-long-ago")
    for _ in range(20):
        make_review(conn, old, days_ago(31), "again")

    page = client.get("/dashboard").text
    shown = [f"c{n}-front" for n in (7, 6, 5, 4, 3)]
    positions = [page.index(front) for front in shown]
    assert positions == sorted(positions)  # most Agains first
    assert "c2-front" not in page and "forgotten-long-ago" not in page
    assert "7 × Again" in page
    assert "/cards/" in page and '/edit" class="card-text">c7-front</a>' in page


def test_hardest_card_text_is_escaped(sara, conn):
    client, _, deck = sara
    card = make_card(conn, deck, "<img src=x onerror=alert(1)>")
    make_review(conn, card, TODAY, "again")
    page = client.get("/dashboard").text
    assert "<img src=x" not in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page


# --- Tiles ---------------------------------------------------------------------------------------


def tile(page: str, label: str) -> str:
    before = page.split(f'<p class="tile-label">{label}</p>')[0]
    return before.rsplit('<p class="tile-number">', 1)[1].split("</p>")[0]


def test_tiles(sara, conn):
    client, owner, deck = sara
    second = make_deck(conn, owner, "French")
    make_card(conn, deck, due_on=TODAY)
    make_card(conn, second, due_on=days_ago(2))  # due across ALL decks
    make_card(conn, deck, due_on=TODAY + timedelta(days=1))  # not due
    for _ in range(4):
        make_card(conn, deck)  # unstudied
    conn.execute("UPDATE users SET new_cards_per_day = 3 WHERE id = %s", (owner,))
    studied = make_card(conn, deck, due_on=TODAY + timedelta(days=1))
    make_review(conn, studied, TODAY, was_new=True)  # 1 of today's 3 new cards used
    for n in range(1, 5):
        make_review(conn, studied, days_ago(n))  # reviews on each of the 4 days before
    make_review(conn, studied, days_ago(10))  # outside the 7-day tile

    page = client.get("/dashboard").text
    assert tile(page, "due today") == "2"
    assert tile(page, "new available") == "2"  # min(4 unstudied, 3 − 1 remaining)
    assert tile(page, "day streak").startswith("5")  # today + the 4 days before
    assert tile(page, "reviews in the last 7 days") == "5"


def test_streak_alive_until_end_of_today(sara, conn):
    client, _, deck = sara
    card = make_card(conn, deck)
    for n in range(1, 6):
        make_review(conn, card, days_ago(n))  # yesterday and the 4 days before; not today
    assert tile(client.get("/dashboard").text, "day streak").startswith("5")


def test_new_user_dashboard(sara):
    client, _, _ = sara
    page = client.get("/dashboard").text
    for label in ("due today", "new available", "day streak", "reviews in the last 7 days"):
        assert tile(page, label).startswith("0")
    assert "Not enough data yet" in page
    assert "No cards answered" in page


def test_dashboard_lists_decks_with_study_buttons(sara, conn):
    client, _, deck = sara
    make_card(conn, deck, due_on=TODAY)
    page = client.get("/dashboard").text
    assert f'href="/decks/{deck}/study"' in page
    assert "Study · 1" in page


def test_dashboard_without_decks_invites_one(client):
    register(client)
    assert "Create your first deck" in client.get("/dashboard").text


def test_dashboard_stays_within_the_query_budget(sara, conn):
    client, owner, deck = sara
    for n in range(5):
        other = make_deck(conn, owner, f"Deck {n}")
        card = make_card(conn, other, due_on=TODAY)
        make_review(conn, card, days_ago(n), "again")
    counter = CountingConnection(conn)
    app.dependency_overrides[get_conn] = lambda: counter
    assert client.get("/dashboard").status_code == 200
    assert counter.count == 5  # user, summary tiles, streak dates, hardest cards, decks
