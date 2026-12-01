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
