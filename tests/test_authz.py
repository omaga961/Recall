"""Authorisation (spec §15 row 3, IDOR): user B must never reach user A's data.

Every attempt answers 404, exactly like an id that doesn't exist, so B can't even learn that
A's deck exists. Later phases add cards, reviews, queue, export, import and generation.
"""

import pytest

from tests.helpers import make_deck, post_form, register, user_id


@pytest.fixture
def two_users(client, make_client, conn):
    """Alice owns a deck. Returns (alice_client, bob_client, alice's deck id)."""
    register(client, email="alice@example.com")
    alice_deck = make_deck(conn, user_id(conn, "alice@example.com"), "Alice's secrets")

    bob = make_client()
    bob.cookies.clear()
    register(bob, email="bob@example.com")
    return client, bob, alice_deck


def deck_name(conn, deck_id):
    row = conn.execute("SELECT name FROM decks WHERE id = %s", (deck_id,)).fetchone()
    return row["name"] if row else None


def test_bob_cannot_view_alices_deck(two_users):
    _, bob, deck = two_users
    response = bob.get(f"/decks/{deck}")
    assert response.status_code == 404
    assert "Alice" not in response.text


def test_bob_cannot_rename_alices_deck(two_users, conn):
    _, bob, deck = two_users
    response = post_form(bob, f"/decks/{deck}/edit", {"name": "pwned"}, "/decks")
    assert response.status_code == 404
    assert deck_name(conn, deck) == "Alice's secrets"


def test_bob_cannot_delete_alices_deck(two_users, conn):
    _, bob, deck = two_users
    response = post_form(bob, f"/decks/{deck}/delete", {"confirm": "yes"}, "/decks")
    assert response.status_code == 404
    assert deck_name(conn, deck) == "Alice's secrets"


def test_bob_does_not_see_alices_deck_in_his_list(two_users):
    alice, bob, _ = two_users
    assert "Alice" not in bob.get("/decks").text
    assert "Alice" in alice.get("/decks").text  # control: the deck really is listed for Alice


# --- Repo level: each query protects itself, even if a route forgot its ownership check ----


def test_repo_update_and_delete_ignore_other_users_decks(two_users, conn):
    from app.repo import decks

    _, _, deck = two_users
    bob_id = user_id(conn, "bob@example.com")
    assert decks.update(conn, deck, bob_id, "pwned", "") is False
    assert decks.delete(conn, deck, bob_id) is False
    assert deck_name(conn, deck) == "Alice's secrets"


def test_repo_get_ignores_other_users_decks(two_users, conn):
    from datetime import date

    from app.repo import decks

    _, _, deck = two_users
    bob_id = user_id(conn, "bob@example.com")
    assert decks.get_with_counts(conn, deck, bob_id, date(2026, 12, 1)) is None


# --- Cards ---------------------------------------------------------------------------


@pytest.fixture
def alices_card(two_users, conn):
    from tests.helpers import make_card

    alice, bob, deck = two_users
    return alice, bob, deck, make_card(conn, deck, "Alice's question", "Alice's answer")


def test_bob_cannot_open_alices_card(alices_card):
    _, bob, _, card = alices_card
    response = bob.get(f"/cards/{card}/edit")
    assert response.status_code == 404
    assert "Alice" not in response.text


def test_bob_cannot_edit_or_delete_alices_card(alices_card, conn):
    _, bob, _, card = alices_card
    assert (
        post_form(bob, f"/cards/{card}/edit", {"front": "pwned", "back": "x"}, "/decks").status_code
        == 404
    )
    assert post_form(bob, f"/cards/{card}/delete", {}, "/decks").status_code == 404
    row = conn.execute("SELECT front FROM cards WHERE id = %s", (card,)).fetchone()
    assert row["front"] == "Alice's question"


def test_bob_cannot_add_cards_to_alices_deck(alices_card, conn):
    _, bob, deck, _ = alices_card
    response = post_form(bob, f"/decks/{deck}/cards", {"front": "spam", "back": "spam"}, "/decks")
    assert response.status_code == 404
    assert conn.execute("SELECT count(*) AS n FROM cards").fetchone()["n"] == 1


def test_bob_cannot_search_alices_deck(alices_card):
    _, bob, deck, _ = alices_card
    assert bob.get(f"/decks/{deck}", params={"q": "Alice"}).status_code == 404


def test_repo_card_functions_refuse_other_users(alices_card, conn):
    from app.repo import cards

    _, _, deck, card = alices_card
    bob_id = user_id(conn, "bob@example.com")
    assert cards.get_owned(conn, card, bob_id) is None
    assert cards.create(conn, deck, bob_id, "f", "b", None) is None
    assert cards.update_text(conn, card, bob_id, "pwned", "x", None) is False
    assert cards.delete(conn, card, bob_id) is None
    assert cards.count_in_deck(conn, deck, bob_id, None) == 0
    assert cards.list_page(conn, deck, bob_id, None, 1) == []


# --- Studying: queue and review -----------------------------------------------------


def test_bob_cannot_load_alices_queue_or_study_page(alices_card):
    _, bob, deck, _ = alices_card
    assert bob.get(f"/api/decks/{deck}/queue").status_code == 404
    assert bob.get(f"/decks/{deck}/study").status_code == 404


def test_bob_cannot_review_alices_card(alices_card, conn):
    from tests.helpers import csrf_token

    _, bob, _, card = alices_card
    response = bob.post(
        f"/api/cards/{card}/review",
        json={"grade": "easy", "card_version": 1},
        headers={"X-CSRF-Token": csrf_token(bob, "/dashboard")},
    )
    assert response.status_code == 404
    assert conn.execute("SELECT count(*) AS n FROM reviews").fetchone()["n"] == 0
    assert (
        conn.execute("SELECT version FROM cards WHERE id = %s", (card,)).fetchone()["version"] == 1
    )


def test_repo_study_functions_refuse_other_users(alices_card, conn):
    from datetime import date

    from app.repo import cards

    _, _, deck, card = alices_card
    bob_id = user_id(conn, "bob@example.com")
    assert cards.lock_for_review(conn, card, bob_id) is None
    assert cards.new_for_study(conn, deck, bob_id, 20, date(2026, 12, 1)) == []
    assert cards.due_for_review(conn, deck, bob_id, date(2030, 1, 1)) == []


# --- CSV and AI generation ---------------------------------------------------------------------


def test_bob_cannot_export_import_or_generate_into_alices_deck(alices_card, conn):
    from tests.helpers import csrf_token

    _, bob, deck, _ = alices_card
    assert bob.get(f"/decks/{deck}/export.csv").status_code == 404
    assert bob.get(f"/decks/{deck}/import").status_code == 404
    token = csrf_token(bob, "/dashboard")
    imported = bob.post(
        f"/decks/{deck}/import",
        data={"csrf_token": token},
        files={"file": ("x.csv", b"front,back\nspam,spam\n", "text/csv")},
    )
    assert imported.status_code == 404
    assert bob.get(f"/decks/{deck}/generate").status_code == 404
    saved = bob.post(
        f"/decks/{deck}/generate/save",
        data={"csrf_token": token, "front": "spam", "back": "spam", "keep": "0"},
    )
    assert saved.status_code == 404
    assert conn.execute("SELECT count(*) AS n FROM cards").fetchone()["n"] == 1
