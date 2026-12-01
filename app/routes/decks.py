"""Decks (spec F2): list, create, view, rename/describe, delete.

Deck ids in URLs use the `:int` path convertor, so /decks/abc or /decks/-1 simply don't
match a route and get the normal 404 page.
"""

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
from app.repo import decks
from app.security import require_user
from app.sessions import flash
from app.templating import render
from app.validation import clean_deck

router = APIRouter()

NAME_TAKEN = "You already have a deck with that name."


def _deck_not_found() -> AppError:
    return AppError(404, "deck_not_found", "That deck doesn't exist.")


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _owned_deck(
    conn: Connection, deck_id: int, user: dict[str, Any], now: datetime
) -> dict[str, Any]:
    deck = decks.get_with_counts(conn, deck_id, user["id"], user_today(user["timezone"], now))
    if deck is None:
        # 404, never 403: a stranger's deck must look exactly like one that doesn't exist.
        raise _deck_not_found()
    return deck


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
    return _redirect(f"/decks/{deck_id}")


@router.get("/decks/{deck_id:int}")
def deck_detail(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = _owned_deck(conn, deck_id, user, now)
    return render(request, "deck_detail.html", {"deck": deck, "values": deck, "errors": {}})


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
    current = _owned_deck(conn, deck_id, user, now)
    deck = clean_deck(name, description)
    if not deck.errors:
        try:
            with conn.transaction():
                decks.update(conn, deck_id, user["id"], deck.name, deck.description)
        except UniqueViolation:
            deck.errors["name"] = NAME_TAKEN
    if deck.errors:
        values = {"name": deck.name, "description": deck.description}
        context = {"deck": current, "values": values, "errors": deck.errors, "editing": True}
        return render(request, "deck_detail.html", context, status_code=400)

    flash(request, "Deck saved.")
    return _redirect(f"/decks/{deck_id}")


@router.post("/decks/{deck_id:int}/delete")
def delete_deck(
    request: Request,
    deck_id: int,
    confirm: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = _owned_deck(conn, deck_id, user, now)
    # The confirmation step: the form's checkbox must be ticked, or nothing is deleted.
    if confirm != "yes":
        errors = {"confirm": "Tick the box to confirm you want to delete this deck."}
        context = {"deck": deck, "values": deck, "errors": errors}
        return render(request, "deck_detail.html", context, status_code=400)

    decks.delete(conn, deck_id, user["id"])
    flash(request, f"Deck “{deck['name']}” deleted.")
    return _redirect("/decks")
