"""Cards (spec F3): add to a deck, edit, delete."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from psycopg import Connection
from starlette.responses import Response

from app.clock import get_now
from app.db import get_conn
from app.errors import AppError
from app.repo import cards
from app.routes.decks import owned_deck, redirect, render_deck_page
from app.security import require_user
from app.sessions import flash
from app.templating import render
from app.validation import clean_card

router = APIRouter()


def _card_not_found() -> AppError:
    return AppError(404, "card_not_found", "That card doesn't exist.")


def _owned_card(conn: Connection, card_id: int, user: dict[str, Any]) -> dict[str, Any]:
    card = cards.get_owned(conn, card_id, user["id"])
    if card is None:
        raise _card_not_found()
    return card


@router.post("/decks/{deck_id:int}/cards")
def add_card(
    request: Request,
    deck_id: int,
    front: str = Form(""),
    back: str = Form(""),
    hint: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    card = clean_card(front, back, hint)
    if card.errors:
        values = {"front": card.front, "back": card.back, "hint": card.hint or ""}
        return render_deck_page(
            request, conn, user, deck, card_values=values, card_errors=card.errors, status=400
        )

    cards.create(conn, deck_id, user["id"], card.front, card.back, card.hint)
    flash(request, "Card added.")
    # The "add another" flow: back to an empty form with the cursor in the front field.
    # No #fragment in this URL: Chrome ignores autofocus (and drops script-set focus) when
    # the URL has one. Focusing the field scrolls it into view anyway. Found in P16.
    return redirect(f"/decks/{deck_id}?added=1")


@router.get("/cards/{card_id:int}/edit")
def edit_card_form(
    request: Request,
    card_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
) -> Response:
    card = _owned_card(conn, card_id, user)
    values = {"front": card["front"], "back": card["back"], "hint": card["hint"] or ""}
    return render(request, "card_edit.html", {"card": card, "values": values, "errors": {}})


@router.post("/cards/{card_id:int}/edit")
def edit_card(
    request: Request,
    card_id: int,
    front: str = Form(""),
    back: str = Form(""),
    hint: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
) -> Response:
    current = _owned_card(conn, card_id, user)
    card = clean_card(front, back, hint)
    if card.errors:
        values = {"front": card.front, "back": card.back, "hint": card.hint or ""}
        context = {"card": current, "values": values, "errors": card.errors}
        return render(request, "card_edit.html", context, status_code=400)

    cards.update_text(conn, card_id, user["id"], card.front, card.back, card.hint)
    flash(request, "Card saved.")
    return redirect(f"/decks/{current['deck_id']}")


@router.post("/cards/{card_id:int}/delete")
def delete_card(
    request: Request,
    card_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
) -> Response:
    deck_id = cards.delete(conn, card_id, user["id"])
    if deck_id is None:
        raise _card_not_found()
    flash(request, "Card deleted.")
    return redirect(f"/decks/{deck_id}")
