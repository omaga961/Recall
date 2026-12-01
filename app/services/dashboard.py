"""Turns the raw counts from repo.stats into what the dashboard shows."""

from datetime import datetime
from typing import Any

from psycopg import Connection

from app.clock import compute_streak, user_today
from app.repo import decks, stats

# Below this many reviews of already-learned cards, a percentage would mostly be noise.
RETENTION_MIN_REVIEWS = 20


def retention_percent(good: int, total: int) -> int | None:
    """Share of non-new reviews answered Good or Easy, or None if there's too little data."""
    if total < RETENTION_MIN_REVIEWS:
        return None
    return round(100 * good / total)


def build(conn: Connection, user: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Everything on the dashboard, in 4 queries (plus the 1 that loaded the user)."""
    today = user_today(user["timezone"], now)
    totals = stats.summary(conn, user["id"], today)
    remaining_new = max(0, user["new_cards_per_day"] - totals["introduced_today"])
    return {
        "today": today,
        "due_today": totals["due_today"],
        # What you could actually study today: limited by both the cards you have and the
        # day's remaining new-card allowance.
        "new_available": min(totals["unstudied"], remaining_new),
        "streak": compute_streak(stats.review_dates(conn, user["id"], today), today),
        "reviews_recent": totals["reviews_recent"],
        "retention": retention_percent(totals["retention_good"], totals["retention_total"]),
        "retention_reviews": totals["retention_total"],
        "hardest": stats.hardest_cards(conn, user["id"], today),
        "decks": decks.list_with_counts(conn, user["id"], today),
    }
