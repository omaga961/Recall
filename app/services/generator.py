"""The AI card generator (spec F7, §14).

"Model output is untrusted input." The model only SUGGESTS cards: they are validated here,
shown to the user to tick and edit, and validated again (with the normal card rules) before
anything is saved.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from psycopg import Connection

from app.clock import local_day_bounds_utc, user_today
from app.errors import AppError
from app.repo import ai, cards
from app.services.llm import LLMClient, LLMUnavailable
from app.validation import CARD_BACK_MAX, CARD_FRONT_MAX, normalize_text

log = logging.getLogger("recall.ai")

NOTES_MIN = 50
NOTES_MAX = 4000
MAX_CARDS = 20

UNAVAILABLE = "The card generator is unavailable — you can still add cards by hand."
INVALID_OUTPUT = "The generator returned something unusable. Please try again."
NOTHING_FOUND = "Couldn't find anything to turn into cards."


@dataclass
class Batch:
    cards: list[dict[str, str]] = field(default_factory=list)
    dropped: int = 0  # wrong type or outside the length limits
    duplicates: int = 0  # same front as another suggestion or an existing card
    message: str | None = None


def notes_error(notes: str) -> str | None:
    if len(notes) < NOTES_MIN:
        return f"Paste at least {NOTES_MIN} characters of notes."
    if len(notes) > NOTES_MAX:
        return f"Paste at most {NOTES_MAX} characters at a time."
    return None


def used_today(conn: Connection, user: dict[str, Any], now: datetime) -> int:
    """Generations so far in the user's own local day (D2: every attempt counts)."""
    start, end = local_day_bounds_utc(user["timezone"], user_today(user["timezone"], now))
    return ai.count_between(conn, user["id"], start, end)


def reserve_slot(
    conn: Connection, user: dict[str, Any], input_chars: int, now: datetime, quota: int
) -> int:
    """Check the quota and claim a slot in ONE transaction, then commit before the model call.

    The row lock makes two simultaneous requests take turns, so they can't both see "9 used"
    and both go ahead. Committing here, before the up-to-30-second model call, releases the
    lock quickly and makes the slot count for every other request immediately.
    """
    with conn.transaction():
        ai.lock_user(conn, user["id"])
        if used_today(conn, user, now) >= quota:
            raise AppError(
                429,
                "ai_quota_exceeded",
                f"You've used today's {quota} generations. More tomorrow.",
            )
        generation_id = ai.reserve(conn, user["id"], input_chars, now)
    conn.commit()
    return generation_id


def parse_cards(text: str) -> list[Any] | None:
    """The model's JSON → its list of card objects, or None if it isn't the agreed shape."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("cards"), list):
        return None
    return data["cards"]


def clean_batch(raw_cards: list[Any], existing_fronts: set[str]) -> Batch:
    """Apply the output contract to each suggestion. Bad cards are dropped one by one; one
    bad card never throws away the good ones."""
    batch = Batch()
    seen = set(existing_fronts)
    for raw in raw_cards:
        if len(batch.cards) == MAX_CARDS:
            break  # more than 20 suggestions: keep the first 20 valid ones (D19)
        if not isinstance(raw, dict):
            batch.dropped += 1
            continue
        front, back = raw.get("front"), raw.get("back")
        if not isinstance(front, str) or not isinstance(back, str):
            batch.dropped += 1
            continue
        front, back = normalize_text(front), normalize_text(back)
        if not (1 <= len(front) <= CARD_FRONT_MAX and 1 <= len(back) <= CARD_BACK_MAX):
            batch.dropped += 1
            continue
        if front.lower() in seen:
            batch.duplicates += 1
            continue
        seen.add(front.lower())
        # A NEW dict with only the two fields we know: unexpected keys are never passed on.
        batch.cards.append({"front": front, "back": back})
    return batch


def generate(
    conn: Connection,
    llm: LLMClient | None,
    user: dict[str, Any],
    deck_id: int,
    notes: str,
    now: datetime,
    quota: int,
) -> Batch:
    if llm is None:  # no API key configured: fail gracefully, without using a slot
        raise AppError(503, "ai_unavailable", UNAVAILABLE)

    generation_id = reserve_slot(conn, user, len(notes), now, quota)
    tokens_in = tokens_out = 0

    def finish(status: str, cards_returned: int = 0) -> None:
        ai.finish(
            conn,
            generation_id,
            status=status,
            cards_returned=cards_returned,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
        )
        # Commit now, so the status and token counts (the cost report) are kept even if
        # something later in this request fails and rolls the rest back.
        conn.commit()
        # Never log the notes themselves, only their length.
        log.info(
            "ai_generation user=%s chars=%d status=%s cards=%d tokens_in=%d tokens_out=%d",
            user["id"], len(notes), status, cards_returned, tokens_in, tokens_out,
        )  # fmt: skip

    raw_cards = None
    try:
        for strict in (False, True):  # one retry, with a stricter reminder, on bad output
            result = llm.generate(notes, strict)
            tokens_in += result.input_tokens
            tokens_out += result.output_tokens
            raw_cards = parse_cards(result.text)
            if raw_cards is not None:
                break
    except LLMUnavailable:
        finish("error")  # the reserved slot stays used (D2)
        raise AppError(503, "ai_unavailable", UNAVAILABLE) from None

    if raw_cards is None:
        finish("invalid_output")
        raise AppError(503, "ai_invalid_output", INVALID_OUTPUT)

    batch = clean_batch(raw_cards, cards.fronts_in_deck(conn, deck_id, user["id"]))
    if not batch.cards:
        batch.message = NOTHING_FOUND
    finish("ok", len(batch.cards))
    return batch
