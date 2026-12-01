"""Public landing page, the dashboard, and the stats API the dashboard chart calls."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from psycopg import Connection
from starlette.responses import Response

from app.clock import get_now, user_today
from app.db import get_conn
from app.repo import stats
from app.security import current_user_optional, require_api_user, require_user
from app.services import dashboard as dashboard_service
from app.templating import render

router = APIRouter()


@router.get("/")
def landing(
    request: Request, user: dict[str, Any] | None = Depends(current_user_optional)
) -> Response:
    if user:
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "landing.html")


@router.get("/dashboard")
def dashboard(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    context = dashboard_service.build(conn, user, now)
    return render(request, "dashboard.html", {"user": user, **context})


@router.get("/api/stats/daily")
def daily_stats(
    # Outside 1–365, or not a number at all → a 400 JSON error (via the validation handler).
    days: int = Query(30, ge=1, le=365),
    user: dict[str, Any] = Depends(require_api_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> dict:
    today = user_today(user["timezone"], now)
    rows = stats.daily_reviews(conn, user["id"], today, days)
    return {
        "today": today.isoformat(),
        "days": [{"date": row["date"].isoformat(), "reviews": row["reviews"]} for row in rows],
    }
