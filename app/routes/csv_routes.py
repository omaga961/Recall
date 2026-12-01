"""CSV export and import for a deck (spec F8)."""

from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from psycopg import Connection

from app.clock import get_now
from app.db import get_conn
from app.repo import cards
from app.routes.decks import owned_deck, redirect
from app.security import require_user
from app.services.csv_io import MAX_BYTES, parse_csv, safe_filename, to_csv
from app.sessions import flash
from app.templating import render

router = APIRouter()

MAX_ERRORS_SHOWN = 50


@router.get("/decks/{deck_id:int}/export.csv")
def export_csv(
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    name = safe_filename(deck["name"])
    return Response(
        to_csv(cards.all_in_deck(conn, deck_id, user["id"])),
        media_type="text/csv; charset=utf-8",
        headers={
            # attachment = download, don't display. filename* carries the same safe name for
            # browsers that prefer the RFC 5987 form.
            "Content-Disposition": (
                f"attachment; filename=\"{name}.csv\"; filename*=UTF-8''{quote(name)}.csv"
            )
        },
    )


def _import_page(
    request: Request, deck: dict[str, Any], errors: list[str], status: int = 200
) -> Response:
    shown = errors[:MAX_ERRORS_SHOWN]
    hidden = len(errors) - len(shown)
    context = {"deck": deck, "errors": shown, "hidden_errors": hidden}
    return render(request, "import.html", context, status_code=status)


@router.get("/decks/{deck_id:int}/import")
def import_form(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    return _import_page(request, owned_deck(conn, deck_id, user, now), [])


@router.post("/decks/{deck_id:int}/import")
async def import_csv(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    deck = owned_deck(conn, deck_id, user, now)
    upload = (await request.form()).get("file")
    if upload is None or isinstance(upload, str) or not upload.filename:
        return _import_page(request, deck, ["Choose a .csv file to import."], 400)
    if not upload.filename.lower().endswith(".csv"):
        return _import_page(request, deck, ["Only .csv files can be imported."], 400)

    # Read at most one byte more than allowed: enough to know it's too big, without ever
    # holding a bigger file in memory.
    raw = await upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return _import_page(request, deck, ["The file is larger than 1 MB."], 413)

    parsed = parse_csv(raw)
    if parsed.errors:
        return _import_page(request, deck, parsed.errors, 400)

    existing = cards.fronts_in_deck(conn, deck_id, user["id"])
    imported = skipped = 0
    with conn.transaction():  # every card is saved, or none
        for front, back, hint in parsed.rows:
            if front.lower() in existing:  # already in the deck, or earlier in this file
                skipped += 1
                continue
            existing.add(front.lower())
            cards.create(conn, deck_id, user["id"], front, back, hint)
            imported += 1

    note = f", skipped {skipped} already in the deck" if skipped else ""
    flash(request, f"Imported {imported} {'card' if imported == 1 else 'cards'}{note}.")
    return redirect(f"/decks/{deck_id}")
