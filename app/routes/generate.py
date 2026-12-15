"""AI card generator pages (spec F7): notes → preview with tick boxes → save the ticked cards."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from psycopg import Connection
from starlette.responses import Response

from app.clock import get_now
from app.config import settings
from app.db import get_conn
from app.errors import AppError
from app.repo import cards
from app.routes.decks import owned_deck, redirect
from app.security import require_user
from app.services import generator
from app.services.llm import LLMClient, OpenRouterLLM
from app.sessions import flash
from app.templating import render
from app.validation import clean_card

router = APIRouter()

_llm: LLMClient | None = (
    OpenRouterLLM(settings.llm_api_key, settings.llm_model) if settings.llm_api_key else None
)


def get_llm() -> LLMClient | None:
    """None when no API key is configured: the generator then answers "unavailable"."""
    return _llm


def _form_page(
    request: Request,
    conn: Connection,
    user: dict[str, Any],
    deck: dict[str, Any],
    now: datetime,
    *,
    notes: str = "",
    error: str | None = None,
    status: int = 200,
) -> Response:
    context = {
        "deck": deck,
        "notes": notes,
        "error": error,
        "used": generator.used_today(conn, user, now),
        "quota": settings.ai_daily_quota,
        "notes_min": generator.NOTES_MIN,
        "notes_max": generator.NOTES_MAX,
    }
    return render(request, "generate.html", context, status_code=status)


@router.get("/decks/{deck_id:int}/generate")
def generate_form(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    return _form_page(request, conn, user, owned_deck(conn, deck_id, user, now), now)


@router.post("/decks/{deck_id:int}/generate")
def generate_preview(
    request: Request,
    deck_id: int,
    notes: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
    llm: LLMClient | None = Depends(get_llm),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    notes = notes.replace("\r\n", "\n").strip()
    if error := generator.notes_error(notes):
        return _form_page(request, conn, user, deck, now, notes=notes, error=error, status=400)

    try:
        batch = generator.generate(conn, llm, user, deck_id, notes, now, settings.ai_daily_quota)
    except AppError as exc:  # 429 quota, 503 unavailable / invalid output
        return _form_page(
            request, conn, user, deck, now, notes=notes, error=exc.message, status=exc.status_code
        )

    context = {"deck": deck, "batch": batch, "errors": {}, "kept": None}
    return render(request, "generate_preview.html", context)


@router.post("/decks/{deck_id:int}/generate/save")
async def save_generated(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    form = await request.form()
    fronts = [str(v) for v in form.getlist("front")]
    backs = [str(v) for v in form.getlist("back")]
    kept = {str(v) for v in form.getlist("keep")}
    if len(fronts) != len(backs) or len(fronts) > generator.MAX_CARDS:
        raise AppError(400, "bad_request", "That form wasn't valid. Please generate again.")

    suggestions = [{"front": f, "back": b} for f, b in zip(fronts, backs, strict=True)]
    chosen = [i for i in range(len(suggestions)) if str(i) in kept]

    # Validate AGAIN with the normal card rules: the user may have edited the text.
    errors: dict[int, str] = {}
    cleaned: list[tuple[str, str]] = []
    for i in chosen:
        card = clean_card(suggestions[i]["front"], suggestions[i]["back"])
        if card.errors:
            errors[i] = " ".join(card.errors.values())
        else:
            cleaned.append((card.front, card.back))
    if not chosen:
        errors[-1] = "Tick at least one card to save, or go back to the deck."

    if errors:
        batch = generator.Batch(cards=suggestions)
        context = {"deck": deck, "batch": batch, "errors": errors, "kept": kept}
        return render(request, "generate_preview.html", context, status_code=400)

    existing = cards.fronts_in_deck(conn, deck_id, user["id"])
    saved = skipped = 0
    with conn.transaction():  # all ticked cards are saved together, or none
        for front, back in cleaned:
            if front.lower() in existing:
                skipped += 1
                continue
            existing.add(front.lower())
            cards.create(conn, deck_id, user["id"], front, back, None)
            saved += 1

    note = f" ({skipped} skipped: already in the deck)" if skipped else ""
    flash(request, f"Saved {saved} {'card' if saved == 1 else 'cards'}{note}.")
    return redirect(f"/decks/{deck_id}")
