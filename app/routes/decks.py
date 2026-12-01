"""Decks (spec F2): list, create, view (with its cards, F3), rename/describe, delete.

Deck ids in URLs use the `:int` path convertor, so /decks/abc or /decks/-1 simply don't
match a route and get the normal 404 page.
"""

import math
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from psycopg import Connection
from psycopg.errors import UniqueViolation
from starlette.responses import Response

from app.clock import get_now, user_today
from app.db import get_conn
from app.errors import AppError
from app.repo import cards, decks
from app.security import require_user
from app.sessions import flash
from app.templating import render
from app.validation import clean_deck, clean_search, parse_page

router = APIRouter()

NAME_TAKEN = "You already have a deck with that name."
PREVIEW_CHARS = 80


def deck_not_found() -> AppError:
    return AppError(404, "deck_not_found", "That deck doesn't exist.")


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def owned_deck(
    conn: Connection, deck_id: int, user: dict[str, Any], now: datetime
) -> dict[str, Any]:
    deck = decks.get_with_counts(conn, deck_id, user["id"], user_today(user["timezone"], now))
    if deck is None:
        # 404, never 403: a stranger's deck must look exactly like one that doesn't exist.
        raise deck_not_found()
    return deck


def preview(text: str) -> str:
    """The first 80 characters of a card's back, on one line, for the card list."""
    flat = " ".join(text.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 1].rstrip() + "…"


def render_deck_page(
    request: Request,
    conn: Connection,
    user: dict[str, Any],
    deck: dict[str, Any],
    *,
    q: str | None = None,
    page: int = 1,
    card_values: dict[str, Any] | None = None,
    card_errors: dict[str, str] | None = None,
    deck_values: dict[str, Any] | None = None,
    deck_errors: dict[str, str] | None = None,
    editing: bool = False,
    focus_front: bool = False,
    status: int = 200,
) -> Response:
    """The deck page: counts, search, one page of cards, the add-card form, deck settings.
    Queries: the user (already loaded) + the deck + a count + one page of cards = 4."""
    total = cards.count_in_deck(conn, deck["id"], user["id"], q)
    last_page = max(1, math.ceil(total / cards.PAGE_SIZE))
    page = min(page, last_page)  # ?page=999 shows the last page instead of an empty one
    rows = cards.list_page(conn, deck["id"], user["id"], q, page)
    for row in rows:
        row["back_preview"] = preview(row["back"])

    context = {
        "deck": deck,
        "cards": rows,
        "q": q or "",
        "page": page,
        "last_page": last_page,
        "matching": total,
        "card_values": card_values or {"front": "", "back": "", "hint": ""},
        "card_errors": card_errors or {},
        "values": deck_values or deck,
        "errors": deck_errors or {},
        "editing": editing,
        "focus_front": focus_front,
    }
    return render(request, "deck_detail.html", context, status_code=status)


def _list_page(
    request: Request,
    conn: Connection,
    user: dict[str, Any],
    now: datetime,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    status: int = 200,
) -> Response:
    rows = decks.list_with_counts(conn, user["id"], user_today(user["timezone"], now))
    context = {
        "decks": rows,
        "values": values or {"name": "", "description": ""},
        "errors": errors or {},
    }
    return render(request, "decks.html", context, status_code=status)


@router.get("/decks")
def list_decks(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    return _list_page(request, conn, user, now)


@router.post("/decks")
def create_deck(
    request: Request,
    name: str = Form(""),
    description: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = clean_deck(name, description)
    if not deck.errors:
        try:
            with conn.transaction():  # savepoint, so a duplicate name doesn't break the request
                deck_id = decks.create(conn, user["id"], deck.name, deck.description)
        except UniqueViolation:
            deck.errors["name"] = NAME_TAKEN
    if deck.errors:
        values = {"name": deck.name, "description": deck.description}
        return _list_page(request, conn, user, now, values, deck.errors, status=400)

    flash(request, f"Deck “{deck.name}” created.")
    return redirect(f"/decks/{deck_id}")


@router.get("/decks/{deck_id:int}")
def deck_detail(
    request: Request,
    deck_id: int,
    q: str | None = None,
    page: str | None = None,
    added: str | None = None,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    # `page` is read as text and parsed leniently: ?page=abc or ?page=-1 means page 1 (D6).
    deck = owned_deck(conn, deck_id, user, now)
    return render_deck_page(
        request,
        conn,
        user,
        deck,
        q=clean_search(q),
        page=parse_page(page),
        focus_front=added is not None,
    )


@router.post("/decks/{deck_id:int}/edit")
def edit_deck(
    request: Request,
    deck_id: int,
    name: str = Form(""),
    description: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    current = owned_deck(conn, deck_id, user, now)
    deck = clean_deck(name, description)
    if not deck.errors:
        try:
            with conn.transaction():
                decks.update(conn, deck_id, user["id"], deck.name, deck.description)
        except UniqueViolation:
            deck.errors["name"] = NAME_TAKEN
    if deck.errors:
        values = {"name": deck.name, "description": deck.description}
        return render_deck_page(
            request,
            conn,
            user,
            current,
            deck_values=values,
            deck_errors=deck.errors,
            editing=True,
            status=400,
        )

    flash(request, "Deck saved.")
    return redirect(f"/decks/{deck_id}")


@router.post("/decks/{deck_id:int}/delete")
def delete_deck(
    request: Request,
    deck_id: int,
    confirm: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    # The confirmation step: the form's checkbox must be ticked, or nothing is deleted.
    if confirm != "yes":
        errors = {"confirm": "Tick the box to confirm you want to delete this deck."}
        return render_deck_page(request, conn, user, deck, deck_errors=errors, status=400)

    decks.delete(conn, deck_id, user["id"])
    flash(request, f"Deck “{deck['name']}” deleted.")
    return redirect("/decks")
