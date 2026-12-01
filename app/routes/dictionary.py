"""GET /api/dictionary/{word}: the "Look up" button behind the add-card form (spec F6)."""

from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from psycopg import Connection

from app.clock import get_now
from app.db import get_conn
from app.errors import AppError
from app.security import require_api_user
from app.services.dictionary import DictionaryService, normalize_word
from app.services.rate_limit import SlidingWindowLimiter

router = APIRouter()

# One HTTP client for the process (it keeps connections alive between lookups). A generic
# User-Agent: no user or project details are sent to the third-party API.
_http_client = httpx.Client(headers={"User-Agent": "Recall/1.0 (flashcard study app)"})
_service = DictionaryService(_http_client)
_limiter = SlidingWindowLimiter(limit=30, window=timedelta(minutes=1))


def get_dictionary_service() -> DictionaryService:
    return _service


def get_lookup_limiter() -> SlidingWindowLimiter:
    return _limiter


def close_http_client() -> None:
    _http_client.close()


@router.get("/api/dictionary/{word}")
def look_up(
    word: str,
    user: dict[str, Any] = Depends(require_api_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
    service: DictionaryService = Depends(get_dictionary_service),
    limiter: SlidingWindowLimiter = Depends(get_lookup_limiter),
) -> dict[str, Any]:
    clean = normalize_word(word)  # 400 for anything odd, before any other work
    if not limiter.allow(user["id"], now):
        raise AppError(429, "rate_limited", "That's a lot of lookups. Please wait a minute.")
    return service.lookup(conn, clean, now)
