"""Cards (spec F3): add, edit, delete, search, pagination."""

import re
from datetime import date

import psycopg
import pytest

from app.db import get_conn
from app.main import app
from app.repo.cards import like_pattern
from app.validation import clean_card, normalize_text, parse_page
from tests.helpers import CountingConnection, make_card, make_deck, post_form, register, user_id


@pytest.fixture
def deck(client, conn):
    """Sara is logged in and owns an empty deck. Returns (client, deck_id)."""
    register(client)
    return client, make_deck(conn, user_id(conn), "Biology")


def add_card(client, deck_id, front="What makes ATP?", back="Mitochondria", hint=""):
    return post_form(
        client,
        f"/decks/{deck_id}/cards",
        {"front": front, "back": back, "hint": hint},
        token_from=f"/decks/{deck_id}",
    )


def card_rows(conn):
    return conn.execute("SELECT * FROM cards ORDER BY id").fetchall()


# --- Pure helpers -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("search", "pattern"),
    [
        ("mito", "%mito%"),
        ("100%", r"%100\%%"),
        ("snake_case", r"%snake\_case%"),
        ("back\\slash", r"%back\\slash%"),
    ],
)
def test_like_pattern_escapes_wildcards(search, pattern):
    assert like_pattern(search) == pattern


@pytest.mark.parametrize(
    ("raw", "page"), [(None, 1), ("", 1), ("2", 2), ("0", 1), ("-1", 1), ("abc", 1), ("2.5", 1)]
)
def test_parse_page_is_lenient(raw, page):
    assert parse_page(raw) == page


def test_windows_line_breaks_count_as_one_character():
    assert normalize_text("  a\r\nb\rc  ") == "a\nb\nc"
    # 250 "x\r\n" pairs = 750 raw characters, but only 500 once \r\n is stored as \n.
    front = "x\r\n" * 249 + "xx"
    assert clean_card(front, "back").errors == {}


# --- Add a card ----------------------------------------------------------------------------------


def test_add_card_uses_database_defaults_and_returns_to_an_empty_form(deck, conn):
    client, deck_id = deck
    response = add_card(client, deck_id, hint="ATP")
    assert response.status_code == 303
    # No #fragment: Chrome would ignore autofocus (found in the P16 browser pass).
    assert response.headers["location"] == f"/decks/{deck_id}?added=1"

    (card,) = card_rows(conn)
    assert (card["front"], card["back"], card["hint"]) == ("What makes ATP?", "Mitochondria", "ATP")
    assert float(card["ease"]) == 2.5
    assert (card["interval_days"], card["repetitions"], card["due_on"]) == (0, 0, None)

    page = client.get(response.headers["location"]).text
    assert "Card added." in page
    # The "add another" flow: the front field is empty and focused.
    assert re.search(
        r'<textarea id="f-front" name="front" rows="2"[^>]*autofocus></textarea>', page
    )


def test_empty_hint_is_stored_as_null(deck, conn):
    client, deck_id = deck
    add_card(client, deck_id, hint="   ")
    assert card_rows(conn)[0]["hint"] is None


@pytest.mark.parametrize(
    ("front", "back", "hint", "field"),
    [
        ("", "b", "", "front"),
        ("   ", "b", "", "front"),
        ("f" * 501, "b", "", "front"),
        ("f", "", "", "back"),
        ("f", "b" * 2001, "", "back"),
        ("f", "b", "h" * 201, "hint"),
    ],
    ids=["no-front", "blank-front", "front-501", "no-back", "back-2001", "hint-201"],
)
def test_invalid_card_is_rejected_and_input_kept(deck, conn, front, back, hint, field):
    client, deck_id = deck
    response = add_card(client, deck_id, front, back, hint)
    assert response.status_code == 400
    assert f'id="f-{field}-error"' in response.text
    assert card_rows(conn) == []
    if back.strip():
        assert back[:50] in response.text  # what the user typed is still in the form


def test_exact_limits_are_accepted(deck, conn):
    client, deck_id = deck
    assert add_card(client, deck_id, "f" * 500, "b" * 2000, "h" * 200).status_code == 303


def test_line_breaks_are_kept_and_html_is_text(deck, conn):
    client, deck_id = deck
    add_card(client, deck_id, front="<b>bold?</b>\nsecond line", back="<script>alert(1)</script>")
    page = client.get(f"/decks/{deck_id}").text
    assert '<p class="card-front card-text">&lt;b&gt;bold?&lt;/b&gt;\nsecond line</p>' in page
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


# --- The card list ------------------------------------------------------------------------------


def test_list_shows_front_back_preview_and_due_date(deck, conn):
    client, deck_id = deck
    make_card(conn, deck_id, "New one", "short answer")
    make_card(conn, deck_id, "Studied", "word " * 40, due_on=date(2026, 12, 5))
    page = client.get(f"/decks/{deck_id}").text
    assert "New" in page
    assert "Due 2026-12-05" in page
    preview = re.search(r'<p class="card-back-preview muted">([^<]*)</p>', page).group(1)
    assert preview.endswith("…") and len(preview) == 80


def test_newest_cards_are_listed_first(deck, conn):
    client, deck_id = deck
    for front in ("first", "second", "third"):
        make_card(conn, deck_id, front)
    page = client.get(f"/decks/{deck_id}").text
    assert page.index("third") < page.index("second") < page.index("first")


# --- Search -------------------------------------------------------------------------------------


def test_search_matches_front_or_back_ignoring_case(deck, conn):
    client, deck_id = deck
    make_card(conn, deck_id, "Powerhouse of the cell?", "Mitochondria")
    make_card(conn, deck_id, "What do MITOCHONDRIA make?", "ATP")
    make_card(conn, deck_id, "Ribosomes?", "Protein synthesis")
    page = client.get(f"/decks/{deck_id}", params={"q": "mito"}).text
    assert "Powerhouse" in page and "MITOCHONDRIA" in page
    assert "Ribosomes" not in page
    assert "2 cards match" in page


@pytest.mark.parametrize(
    ("q", "hit", "miss"), [("100%", "100% sure", "100 apples"), ("a_b", "a_b", "aXb")]
)
def test_percent_and_underscore_are_searched_literally(deck, conn, q, hit, miss):
    client, deck_id = deck
    make_card(conn, deck_id, hit, "x")
    make_card(conn, deck_id, miss, "x")
    page = client.get(f"/decks/{deck_id}", params={"q": q}).text
    assert hit in page
    assert miss not in page


def test_search_with_sql_injection_text_is_just_text(deck, conn):
    client, deck_id = deck
    make_card(conn, deck_id, "harmless", "x")
    response = client.get(f"/decks/{deck_id}", params={"q": "' OR 1=1 --"})
    assert response.status_code == 200
    assert "harmless" not in response.text
    assert "No cards match" in response.text


# --- Pagination -----------------------------------------------------------------------------------


@pytest.fixture
def big_deck(deck, conn):
    client, deck_id = deck
    conn.execute(
        "INSERT INTO cards (deck_id, front, back)"
        " SELECT %s, 'card ' || n, 'answer' FROM generate_series(1, 120) AS n",
        (deck_id,),
    )
    return client, deck_id


def rows_on(page_html):
    return page_html.count('<li class="card-row">')


@pytest.mark.parametrize(
    ("page", "shown", "label"),
    [
        ("1", 50, "Page 1 of 3"),
        ("2", 50, "Page 2 of 3"),
        ("3", 20, "Page 3 of 3"),
        ("0", 50, "Page 1 of 3"),
        ("-1", 50, "Page 1 of 3"),
        ("abc", 50, "Page 1 of 3"),
        ("999", 20, "Page 3 of 3"),
    ],
)
def test_pagination_is_lenient(big_deck, page, shown, label):
    client, deck_id = big_deck
    response = client.get(f"/decks/{deck_id}", params={"page": page})
    assert response.status_code == 200
    assert rows_on(response.text) == shown
    assert label in response.text


def test_pagination_links_keep_the_search(big_deck):
    client, deck_id = big_deck
    page = client.get(f"/decks/{deck_id}", params={"q": "card"}).text
    assert f'href="/decks/{deck_id}?q=card&amp;page=2"' in page


def test_deck_page_stays_within_the_query_budget(big_deck, conn):
    client, deck_id = big_deck
    counter = CountingConnection(conn)
    app.dependency_overrides[get_conn] = lambda: counter
    assert client.get(f"/decks/{deck_id}", params={"q": "card", "page": "2"}).status_code == 200
    # user + deck with counts + matching count + one page of cards
    assert counter.count == 4


# --- Edit and delete ------------------------------------------------------------------------------


def test_edit_changes_text_but_keeps_the_schedule(deck, conn):
    client, deck_id = deck
    card_id = make_card(conn, deck_id, "Old", "Old answer", due_on=date(2026, 12, 9))
    conn.execute(
        "UPDATE cards SET ease = 2.14, interval_days = 13, repetitions = 3, lapses = 1,"
        " version = 7 WHERE id = %s",
        (card_id,),
    )
    edit_page = client.get(f"/cards/{card_id}/edit").text
    assert "2026-12-09" in edit_page and "2.14" in edit_page  # schedule shown read-only

    response = post_form(
        client,
        f"/cards/{card_id}/edit",
        {"front": "New", "back": "New answer"},
        f"/decks/{deck_id}",
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/decks/{deck_id}"

    card = conn.execute("SELECT * FROM cards WHERE id = %s", (card_id,)).fetchone()
    assert (card["front"], card["back"]) == ("New", "New answer")
    assert (float(card["ease"]), card["interval_days"], card["repetitions"]) == (2.14, 13, 3)
    assert (card["lapses"], card["due_on"], card["version"]) == (1, date(2026, 12, 9), 7)


def test_invalid_edit_is_rejected(deck, conn):
    client, deck_id = deck
    card_id = make_card(conn, deck_id, "Keep me", "x")
    response = post_form(
        client, f"/cards/{card_id}/edit", {"front": "", "back": "x"}, f"/decks/{deck_id}"
    )
    assert response.status_code == 400
    assert conn.execute("SELECT front FROM cards").fetchone()["front"] == "Keep me"


def test_delete_card(deck, conn):
    client, deck_id = deck
    card_id = make_card(conn, deck_id)
    response = post_form(client, f"/cards/{card_id}/delete", {}, f"/decks/{deck_id}")
    assert response.status_code == 303
    assert response.headers["location"] == f"/decks/{deck_id}"
    assert card_rows(conn) == []


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "424242", "99999999999999999999"])
def test_bad_or_unknown_card_ids_are_404(deck, bad):
    client, _ = deck
    assert client.get(f"/cards/{bad}/edit").status_code == 404


def test_adding_to_an_unknown_deck_is_404(deck, conn):
    client, _ = deck
    assert add_card(client, 424242).status_code == 404
    assert card_rows(conn) == []


def test_database_rejects_overlong_cards_even_if_python_is_bypassed(deck, conn):
    _, deck_id = deck
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        make_card(conn, deck_id, "f" * 501)
