"""Dashboard statistics (spec F5). Every number is computed by SQL aggregation (COUNT,
FILTER, GROUP BY); rows are never loaded into Python to be counted there.

"Last N days" always means the user's last N LOCAL dates, today included, using the
reviews.local_date column that was fixed in the user's own time zone when they reviewed.
"""

from datetime import date, timedelta
from typing import Any

from psycopg import Connection

RETENTION_DAYS = 30
RECENT_DAYS = 7
HARDEST_LIMIT = 5


def summary(conn: Connection, user_id: int, today: date) -> dict[str, Any]:
    """Every dashboard tile in ONE query: two aggregate subqueries, one over the user's cards
    and one over their reviews of the last 30 days, each counting several things at once
    with FILTER."""
    return conn.execute(
        """
        SELECT card_stats.*, review_stats.*
        FROM (
            SELECT count(*) FILTER (WHERE c.due_on <= %(today)s) AS due_today,
                   count(*) FILTER (WHERE c.due_on IS NULL)       AS unstudied
            FROM cards c JOIN decks d ON d.id = c.deck_id
            WHERE d.user_id = %(user_id)s
        ) AS card_stats,
        (
            SELECT count(*) FILTER (WHERE r.was_new AND r.local_date = %(today)s)
                       AS introduced_today,
                   count(*) FILTER (WHERE r.local_date >= %(since_recent)s)
                       AS reviews_recent,
                   -- Retention: reviews of cards that were NOT new, answered Good or Easy.
                   count(*) FILTER (WHERE NOT r.was_new)
                       AS retention_total,
                   count(*) FILTER (WHERE NOT r.was_new AND r.grade IN ('good', 'easy'))
                       AS retention_good
            FROM reviews r
            JOIN cards c ON c.id = r.card_id
            JOIN decks d ON d.id = c.deck_id
            WHERE d.user_id = %(user_id)s
              AND r.local_date BETWEEN %(since_retention)s AND %(today)s
        ) AS review_stats
        """,
        {
            "user_id": user_id,
            "today": today,
            "since_recent": today - timedelta(days=RECENT_DAYS - 1),
            "since_retention": today - timedelta(days=RETENTION_DAYS - 1),
        },
    ).fetchone()


def daily_reviews(conn: Connection, user_id: int, today: date, days: int) -> list[dict[str, Any]]:
    """Reviews per local day for the last `days` days, oldest first, WITH zero days.

    A plain GROUP BY only returns days that have reviews, so the chart would have gaps.
    generate_series() makes one row for every date in the range, and the LEFT JOIN fills in
    the counts, with COALESCE turning "no row" into 0.
    """
    return conn.execute(
        """
        WITH per_day AS (
            SELECT r.local_date, count(*) AS reviews
            FROM reviews r
            JOIN cards c ON c.id = r.card_id
            JOIN decks d ON d.id = c.deck_id
            WHERE d.user_id = %(user_id)s
              AND r.local_date BETWEEN %(start)s AND %(today)s
            GROUP BY r.local_date
        )
        SELECT day::date AS date, COALESCE(per_day.reviews, 0) AS reviews
        FROM generate_series(%(start)s::date, %(today)s::date, interval '1 day') AS day
        LEFT JOIN per_day ON per_day.local_date = day::date
        ORDER BY day
        """,
        {"user_id": user_id, "start": today - timedelta(days=days - 1), "today": today},
    ).fetchall()


def review_dates(conn: Connection, user_id: int, today: date) -> list[date]:
    """Distinct local dates with at least one review, newest first, for the streak.

    400 rows is more than any streak we'd display needs; clock.compute_streak walks them."""
    rows = conn.execute(
        """
        SELECT DISTINCT r.local_date
        FROM reviews r
        JOIN cards c ON c.id = r.card_id
        JOIN decks d ON d.id = c.deck_id
        WHERE d.user_id = %s AND r.local_date <= %s
        ORDER BY r.local_date DESC
        LIMIT 400
        """,
        (user_id, today),
    ).fetchall()
    return [row["local_date"] for row in rows]


def hardest_cards(conn: Connection, user_id: int, today: date) -> list[dict[str, Any]]:
    """The 5 cards answered "Again" most often in the last 30 days."""
    return conn.execute(
        """
        SELECT c.id, c.front, d.name AS deck_name, count(*) AS agains
        FROM reviews r
        JOIN cards c ON c.id = r.card_id
        JOIN decks d ON d.id = c.deck_id
        WHERE d.user_id = %(user_id)s
          AND r.grade = 'again'
          AND r.local_date BETWEEN %(since)s AND %(today)s
        GROUP BY c.id, c.front, d.name
        ORDER BY agains DESC, c.id
        LIMIT %(limit)s
        """,
        {
            "user_id": user_id,
            "since": today - timedelta(days=RETENTION_DAYS - 1),
            "today": today,
            "limit": HARDEST_LIMIT,
        },
    ).fetchall()
