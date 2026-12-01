"""The study screen (spec F4): one HTML shell, plus the JSON API its JavaScript calls."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from psycopg import Connection
from pydantic import BaseModel, ConfigDict
from starlette.responses import Response

from app.clock import get_now
from app.db import get_conn
from app.errors import AppError
from app.repo import decks
from app.scheduler import Grade
from app.security import require_api_user, require_user
from app.services import study
from app.templating import render

router = APIRouter()


class ReviewIn(BaseModel):
    # Anything else (a missing field, grade "great", version "abc") fails validation → 400.
    model_config = ConfigDict(extra="ignore", strict=True)

    grade: Literal["again", "hard", "good", "easy"]
    card_version: int


@router.get("/decks/{deck_id:int}/study")
def study_page(
    request: Request,
    deck_id: int,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
) -> Response:
    deck = decks.get_owned(conn, deck_id, user["id"])
    if deck is None:
        raise AppError(404, "deck_not_found", "That deck doesn't exist.")
    return render(request, "study.html", {"deck": deck})


@router.get("/api/decks/{deck_id:int}/queue")
def queue(
    deck_id: int,
    user: dict[str, Any] = Depends(require_api_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> dict:
    return study.build_queue(conn, user, deck_id, now)


@router.post("/api/cards/{card_id:int}/review")
def review(
    card_id: int,
    body: ReviewIn,
    user: dict[str, Any] = Depends(require_api_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> dict:
    return study.review_card(
        conn, user, card_id, Grade.from_name(body.grade), body.card_version, now
    )
