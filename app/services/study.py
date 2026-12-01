"""Study sessions (spec F4): building the queue and recording one review.

This is the glue between the pure scheduler and the database. It never imports FastAPI;
failures are AppErrors, which the web layer turns into JSON.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from psycopg import Connection

from app.clock import user_today
from app.errors import AppError
from app.repo import cards, decks, reviews
from app.scheduler import CardState, Grade, preview, schedule


def _state(card: dict[str, Any]) -> CardState:
    # NUMERIC comes back from Postgres as Decimal; the scheduler's dataclass holds a float.
    return CardState(
        ease=float(card["ease"]),
        interval_days=card["interval_days"],
        repetitions=card["repetitions"],
        lapses=card["lapses"],
    )


def _queue_item(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": card["id"],
        "version": card["version"],
        "is_new": card["due_on"] is None,
        "front": card["front"],
        "back": card["back"],
        "hint": card["hint"],
        # The button labels come from the server's own scheduler, so the browser never needs
        # a second copy of the algorithm that could drift out of sync.
        "preview": preview(_state(card)),
    }


def build_queue(conn: Connection, user: dict[str, Any], deck_id: int, now: datetime) -> dict:
    deck = decks.get_owned(conn, deck_id, user["id"])
    if deck is None:
        raise AppError(404, "deck_not_found", "That deck doesn't exist.")

    today = user_today(user["timezone"], now)
    due = cards.due_for_review(conn, deck_id, user["id"], today)
    new = cards.new_for_study(conn, deck_id, user["id"], user["new_cards_per_day"], today)
    next_due = None
    if not due and not new:
        next_due = cards.next_due_on(conn, deck_id, user["id"], today)

    return {
        "deck": {"id": deck["id"], "name": deck["name"]},
        "today": today.isoformat(),
        "cards": [_queue_item(c) for c in [*due, *new]],  # reviews first, then new cards
        "counts": {"due": len(due), "new": len(new)},
        "next_due_on": next_due.isoformat() if next_due else None,
    }


def review_card(
    conn: Connection,
    user: dict[str, Any],
    card_id: int,
    grade: Grade,
    card_version: int,
    now: datetime,
) -> dict[str, Any]:
    """Grade one card: lock it, check its version, schedule it, save it, log it.

    All in one transaction: the card's new state and its review-log row are saved together
    or not at all.
    """
    with conn.transaction():
        card = cards.lock_for_review(conn, card_id, user["id"])
        if card is None:
            raise AppError(404, "card_not_found", "That card doesn't exist.")
        if card["version"] != card_version:
            # Optimistic locking: the browser graded an old copy (a double-click, a second
            # tab). Rejecting it means one press of a button creates exactly one review.
            raise AppError(
                409, "stale_version", "This card changed since it was shown. It was skipped."
            )

        # Where "today" is decided for this review: the user's own time zone, at this moment.
        today = user_today(card["timezone"], now)
        new_state, due_on = schedule(_state(card), grade, today)
        ease = Decimal(str(new_state.ease))  # exact two decimals for the NUMERIC(4,2) column

        saved = cards.apply_review(
            conn,
            card_id,
            card_version,
            ease=ease,
            interval_days=new_state.interval_days,
            repetitions=new_state.repetitions,
            lapses=new_state.lapses,
            due_on=due_on,
            now=now,
        )
        if saved is None:  # unreachable while the row lock is held; kept as a safety net
            raise AppError(409, "stale_version", "This card changed since it was shown.")

        reviews.insert(
            conn,
            card_id=card_id,
            grade=grade.name.lower(),
            was_new=card["due_on"] is None,  # never studied before this review
            ease_after=ease,
            interval_after=new_state.interval_days,
            reviewed_at=now,
            local_date=today,
        )

    return {
        "id": saved["id"],
        "version": saved["version"],
        "ease": float(saved["ease"]),
        "interval_days": saved["interval_days"],
        "repetitions": saved["repetitions"],
        "due_on": saved["due_on"].isoformat(),
        # Fresh button labels, for when "Again" puts this card back in today's session.
        "preview": preview(new_state),
    }
