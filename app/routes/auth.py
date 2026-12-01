"""Register, log in, log out (spec F1). Forms use Post/Redirect/Get: success → 303 redirect;
failure → the same form again with 400 (or 429), the user's input kept and errors shown."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from psycopg import Connection
from psycopg.errors import UniqueViolation
from starlette.responses import Response

from app.clock import get_now, timezone_choices, valid_timezone
from app.db import get_conn
from app.repo import users
from app.security import (
    attempt_login,
    current_user_optional,
    email_error,
    hash_password,
    normalize_email,
    password_error,
)
from app.sessions import end_session, flash, start_user_session
from app.templating import render

router = APIRouter()

LOGIN_FAILED = "Email or password is incorrect."
LOCKED_OUT = "Too many failed attempts. Please wait 15 minutes and try again."
EMAIL_TAKEN = "An account with that email already exists."


def _to_dashboard() -> RedirectResponse:
    return RedirectResponse("/dashboard", status_code=303)


def _register_page(
    request: Request, values: dict[str, str], errors: dict[str, str], status: int = 200
) -> Response:
    context = {"values": values, "errors": errors, "timezones": timezone_choices()}
    return render(request, "register.html", context, status_code=status)


@router.get("/register")
def register_form(
    request: Request, user: dict[str, Any] | None = Depends(current_user_optional)
) -> Response:
    if user:
        return _to_dashboard()
    return _register_page(request, {"email": "", "timezone": ""}, {})


@router.post("/register")
def register(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    password_confirm: str = Form(""),
    timezone: str = Form(""),
    conn: Connection = Depends(get_conn),
    user: dict[str, Any] | None = Depends(current_user_optional),
) -> Response:
    if user:
        return _to_dashboard()

    email = normalize_email(email)
    errors: dict[str, str] = {}
    if message := email_error(email):
        errors["email"] = message
    if message := password_error(password):
        errors["password"] = message
    elif password != password_confirm:
        errors["password_confirm"] = "The two passwords don't match."  # noqa: S105
    if not valid_timezone(timezone):
        errors["timezone"] = "Choose a time zone from the list."
    if not errors and users.get_by_email(conn, email):
        errors["email"] = EMAIL_TAKEN

    if not errors:
        try:
            # A savepoint: if a double-click raced us to the same email, only this INSERT is
            # undone and the connection stays usable for rendering the error.
            with conn.transaction():
                user_id = users.create(conn, email, hash_password(password), timezone)
        except UniqueViolation:
            errors["email"] = EMAIL_TAKEN

    if errors:
        # Passwords are never sent back to the browser, not even into the form.
        return _register_page(request, {"email": email, "timezone": timezone}, errors, 400)

    start_user_session(request, user_id)
    return _to_dashboard()


@router.get("/login")
def login_form(
    request: Request, user: dict[str, Any] | None = Depends(current_user_optional)
) -> Response:
    if user:
        return _to_dashboard()
    return render(request, "login.html", {"email": "", "error": None})


@router.post("/login")
def login(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    conn: Connection = Depends(get_conn),
    now: datetime = Depends(get_now),
) -> Response:
    email = normalize_email(email)
    result = attempt_login(conn, email, password, now)
    if result.locked:
        return render(request, "login.html", {"email": email, "error": LOCKED_OUT}, 429)
    if result.user is None:
        # One message for unknown email AND wrong password: no hint about which accounts exist.
        return render(request, "login.html", {"email": email, "error": LOGIN_FAILED}, 400)

    start_user_session(request, result.user["id"])
    return _to_dashboard()


@router.post("/logout")
def logout(request: Request) -> Response:
    # POST only: a GET logout could be triggered by any <img src="/logout"> on another site.
    end_session(request)
    flash(request, "You've been logged out.")
    return RedirectResponse("/", status_code=303)
