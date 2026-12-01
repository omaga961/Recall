"""Settings (spec F9): time zone and new cards per day, password change, account deletion.

One page with three independent forms; each POSTs to /settings with a hidden `action` (D25).
"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from psycopg import Connection
from starlette.responses import Response

from app.clock import get_now, timezone_choices, valid_timezone
from app.config import settings
from app.db import get_conn
from app.errors import AppError
from app.repo import users
from app.security import (
    hash_password,
    normalize_email,
    password_error,
    require_user,
    verify_password,
)
from app.services.generator import used_today
from app.sessions import end_session, flash, start_user_session
from app.templating import render

router = APIRouter()

NEW_CARDS_MIN, NEW_CARDS_MAX = 0, 100


def _page(
    request: Request,
    conn: Connection,
    user: dict[str, Any],
    now: datetime,
    *,
    section: str | None = None,
    errors: dict[str, str] | None = None,
    values: dict[str, Any] | None = None,
    status: int = 200,
) -> Response:
    context = {
        "user": user,
        "timezones": timezone_choices(),
        "values": values
        or {"timezone": user["timezone"], "new_cards_per_day": user["new_cards_per_day"]},
        "errors": errors or {},
        "section": section,
        "ai_used": used_today(conn, user, now),
        "ai_quota": settings.ai_daily_quota,
    }
    return render(request, "settings.html", context, status_code=status)


@router.get("/settings")
def settings_page(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    return _page(request, conn, user, now)


@router.post("/settings")
def update_settings(
    request: Request,
    action: str = Form(""),
    timezone: str = Form(""),
    new_cards_per_day: str = Form(""),
    current_password: str = Form(""),
    new_password: str = Form(""),
    new_password_confirm: str = Form(""),
    confirm_email: str = Form(""),
    user: dict[str, Any] = Depends(require_user),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    if action == "preferences":
        errors = {}
        if not valid_timezone(timezone):
            errors["timezone"] = "Choose a time zone from the list."
        raw = new_cards_per_day.strip()
        if not (raw.isdigit() and NEW_CARDS_MIN <= int(raw) <= NEW_CARDS_MAX):
            errors["new_cards_per_day"] = (
                f"Enter a whole number from {NEW_CARDS_MIN} to {NEW_CARDS_MAX}."
            )
        if errors:
            values = {"timezone": timezone, "new_cards_per_day": new_cards_per_day}
            return _page(
                request,
                conn,
                user,
                now,
                section="preferences",
                errors=errors,
                values=values,
                status=400,
            )
        users.update_preferences(conn, user["id"], timezone, int(raw))
        flash(request, "Preferences saved.")

    elif action == "password":
        errors = {}
        if not verify_password(user["password_hash"], current_password):
            errors["current_password"] = "That isn't your current password."  # noqa: S105
        elif message := password_error(new_password):
            errors["new_password"] = message
        elif new_password != new_password_confirm:
            errors["new_password_confirm"] = "The two passwords don't match."  # noqa: S105
        if errors:
            return _page(request, conn, user, now, section="password", errors=errors, status=400)
        users.set_password_hash(conn, user["id"], hash_password(new_password))
        # A fresh session (new CSRF token) after a credential change.
        start_user_session(request, user["id"])
        flash(request, "Password changed.")

    elif action == "delete_account":
        # Typing the email proves it's deliberate, not a stray click.
        if normalize_email(confirm_email) != user["email"]:
            errors = {"confirm_email": "Type your account's email address exactly to confirm."}
            return _page(request, conn, user, now, section="delete", errors=errors, status=400)
        users.delete(conn, user["id"])
        end_session(request)
        flash(request, "Your account and all of its data were deleted.")
        return RedirectResponse("/", status_code=303)

    else:
        raise AppError(400, "bad_request", "Unknown settings action.")

    return RedirectResponse("/settings", status_code=303)
