"""Decks (spec F2)."""

from datetime import UTC, date, datetime

import pytest
from psycopg import sql

from app.db import get_conn
from app.main import app
from tests.helpers import (
    CountingConnection,
    make_card,
    make_deck,
    post_form,
    register,
    user_id,
)


@pytest.fixture
def sara(client, conn):
    """A logged-in browser for Sara (Asia/Beirut). Returns (client, her user id)."""
    register(client)
    return client, user_id(conn)


def create_deck(client, name="Biology", description=""):
    return post_form(client, "/decks", {"name": name, "description": description}, "/decks")


def deck_count(conn) -> int:
    return conn.execute("SELECT count(*) AS n FROM decks").fetchone()["n"]


# --- List and create --------------------------------------------------------------------------


def test_empty_state_invites_the_first_deck(sara):
    client, _ = sara
    body = client.get("/decks").text
    assert "No decks yet" in body
    assert "Create your first deck" in body


def test_create_deck_redirects_to_it(sara, conn):
    client, _ = sara
    response = create_deck(client, "  Biology – Cells  ", "Lecture 3")
    assert response.status_code == 303
    deck_id = conn.execute("SELECT id, name FROM decks").fetchone()
    assert deck_id["name"] == "Biology – Cells"  # trimmed
    assert response.headers["location"] == f"/decks/{deck_id['id']}"

    page = client.get(response.headers["location"]).text
    assert "Deck “Biology – Cells” created." in page
    assert "Lecture 3" in page
    assert "Biology – Cells" in client.get("/decks").text


@pytest.mark.parametrize(
    ("name", "description", "message"),
    [
        ("", "", "Give your deck a name."),
        ("     ", "", "Give your deck a name."),
        ("x" * 81, "", "80 characters"),
        ("Fine", "d" * 301, "300 characters"),
    ],
    ids=["empty", "only-spaces", "81-chars", "301-char-description"],
)
def test_invalid_deck_is_rejected_and_input_kept(sara, conn, name, description, message):
    client, _ = sara
    response = create_deck(client, name, description)
    assert response.status_code == 400
    assert message in response.text
    assert deck_count(conn) == 0


def test_limits_are_inclusive(sara, conn):
    client, _ = sara
    assert create_deck(client, "x" * 80, "d" * 300).status_code == 303


def test_deck_names_are_unique_per_user_ignoring_case(sara, make_client, conn):
    client, _ = sara
    create_deck(client, "Biology")
    response = create_deck(client, "BIOLOGY")
    assert response.status_code == 400
    assert "already have a deck with that name" in response.text
    assert 'value="BIOLOGY"' in response.text  # the user's input is kept

    other = make_client()
    other.cookies.clear()
    register(other, email="omar@example.com")
    assert create_deck(other, "Biology").status_code == 303  # other users may reuse it


def test_script_in_name_is_shown_as_text(sara):
    client, _ = sara
    evil = "<script>alert(1)</script>"
    location = create_deck(client, evil, evil).headers["location"]
    for page in (client.get(location).text, client.get("/decks").text):
        assert evil not in page
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_decks_are_sorted_ignoring_case(sara, conn):
    client, owner = sara
    for name in ("zoology", "Biology", "art"):
        make_deck(conn, owner, name)
    body = client.get("/decks").text
    assert body.index("art") < body.index("Biology") < body.index("zoology")


# --- Counts ------------------------------------------------------------------------------------


def test_counts_due_new_and_total(sara, conn, clock):
    client, owner = sara
    clock.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # 14:00 on Dec 1 in Beirut
    deck = make_deck(conn, owner, "Biology")
    make_card(conn, deck, due_on=date(2026, 11, 30))  # overdue → due
    make_card(conn, deck, due_on=date(2026, 12, 1))  # due today → due
    make_card(conn, deck, due_on=date(2026, 12, 2))  # tomorrow → not due
    make_card(conn, deck)  # new
    make_card(conn, deck)  # new
    make_deck(conn, owner, "Empty")

    rows = {r["name"]: r for r in _deck_rows(client, conn, owner)}
    assert (rows["Biology"]["due"], rows["Biology"]["new"], rows["Biology"]["total"]) == (2, 2, 5)
    assert (rows["Empty"]["due"], rows["Empty"]["new"], rows["Empty"]["total"]) == (0, 0, 0)
    assert "<strong>2</strong> due" in client.get(f"/decks/{deck}").text


def test_due_count_uses_the_users_own_today(sara, conn, clock):
    client, owner = sara
    deck = make_deck(conn, owner)
    make_card(conn, deck, due_on=date(2026, 11, 19))
    clock.now = datetime(2026, 11, 18, 23, 30, tzinfo=UTC)  # already the 19th in Beirut
    assert "Study · 1" in client.get("/decks").text


def _deck_rows(client, conn, owner):
    from app.repo import decks

    return decks.list_with_counts(conn, owner, date(2026, 12, 1))


def test_deck_list_runs_one_query_for_all_decks(sara, conn):
    client, owner = sara
    for i in range(30):
        deck = make_deck(conn, owner, f"Deck {i}")
        make_card(conn, deck)

    counter = CountingConnection(conn)
    app.dependency_overrides[get_conn] = lambda: counter
    response = client.get("/decks")

    assert response.status_code == 200
    assert response.text.count('class="deck-row') == 30
    # 1 query to load the logged-in user + 1 query for every deck and all of its counts.
    assert counter.count == 2


# --- Edit and delete ------------------------------------------------------------------------------


def test_rename_and_describe(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner, "Bio")
    response = post_form(
        client, f"/decks/{deck}/edit", {"name": "Biology", "description": "Cells"}, "/decks"
    )
    assert response.status_code == 303
    row = conn.execute("SELECT name, description FROM decks WHERE id = %s", (deck,)).fetchone()
    assert (row["name"], row["description"]) == ("Biology", "Cells")


def test_saving_a_deck_under_its_own_name_is_fine(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner, "Biology")
    data = {"name": "Biology", "description": "new text"}
    assert post_form(client, f"/decks/{deck}/edit", data, "/decks").status_code == 303


def test_rename_to_a_taken_name_is_rejected(sara, conn):
    client, owner = sara
    make_deck(conn, owner, "Biology")
    deck = make_deck(conn, owner, "Chemistry")
    response = post_form(client, f"/decks/{deck}/edit", {"name": "biology"}, "/decks")
    assert response.status_code == 400
    assert "already have a deck with that name" in response.text
    assert conn.execute("SELECT name FROM decks WHERE id = %s", (deck,)).fetchone()["name"] == (
        "Chemistry"
    )


def test_delete_needs_the_confirmation_box(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    response = post_form(client, f"/decks/{deck}/delete", {}, "/decks")
    assert response.status_code == 400
    assert "Tick the box" in response.text
    assert deck_count(conn) == 1


def test_delete_removes_the_deck_its_cards_and_reviews(sara, conn):
    client, owner = sara
    deck = make_deck(conn, owner)
    card = make_card(conn, deck)
    conn.execute(
        "INSERT INTO reviews (card_id, grade, was_new, ease_after, interval_after, local_date)"
        " VALUES (%s, 'good', true, 2.5, 1, '2026-12-01')",
        (card,),
    )
    response = post_form(client, f"/decks/{deck}/delete", {"confirm": "yes"}, "/decks")
    assert response.status_code == 303
    assert response.headers["location"] == "/decks"
    for table in ("decks", "cards", "reviews"):
        query = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
        n = conn.execute(query).fetchone()["n"]
        assert n == 0, table


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "999999", "99999999999999999999"])
def test_bad_or_unknown_deck_ids_are_404(sara, bad):
    client, _ = sara
    assert client.get(f"/decks/{bad}").status_code == 404


def test_decks_require_login(client):
    response = client.get("/decks", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
