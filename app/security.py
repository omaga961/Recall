"""Passwords, login lock-out, CSRF checking and "who is logged in" (spec F1, §15).

Every rule here must be explainable in the defence; the comments say why, not just what.
"""

import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from psycopg import Connection

from app.db import get_conn
from app.errors import AppError, LoginRequired
from app.repo import login_attempts, users
from app.sessions import end_session, session_user_id

# ---- Passwords ---------------------------------------------------------------------------

# Argon2id with the library's current recommended parameters. It is deliberately slow and
# memory-hungry, so an attacker who steals the users table can try only a handful of guesses
# per second per core, unlike SHA-256, which a GPU computes billions of times per second.
# Each hash embeds its own random salt, so identical passwords get different hashes.
_hasher = PasswordHasher()

# Verified against when the email is unknown, so "no such user" takes as long as "wrong
# password" and response timing doesn't reveal which emails have accounts.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")

PASSWORD_MIN = 10
PASSWORD_MAX = 128
EMAIL_MAX = 254
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError, InvalidHashError:
        return False


def normalize_email(raw: str) -> str:
    # "  Sara@Example.COM " and "sara@example.com" are the same account.
    return raw.strip().lower()


def email_error(email: str) -> str | None:
    if not email:
        return "Enter your email address."
    if len(email) > EMAIL_MAX or not _EMAIL_SHAPE.match(email):
        return "Enter a valid email address, like name@example.com."
    return None


def password_error(password: str) -> str | None:
    # len() counts characters (code points), so Arabic letters and emoji count as one each.
    if len(password) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX} characters."
    return None


# ---- Login and lock-out ----------------------------------------------------------------------

LOCKOUT_THRESHOLD = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
ATTEMPT_RETENTION = timedelta(days=1)


@dataclass(frozen=True)
class LoginResult:
    user: dict[str, Any] | None = None
    locked: bool = False


def attempt_login(conn: Connection, email: str, password: str, now: datetime) -> LoginResult:
    """Check credentials, enforcing the lock-out. Never says WHICH part was wrong."""
    if not email or not password:
        return LoginResult()

    # 5 failures for this email in the last 15 minutes (since its last success) → locked.
    # Attempts made while locked are not recorded, so the lock lifts 15 minutes after the
    # 5th failure instead of being extended forever by an attacker who keeps trying.
    # Keyed by email, so it also applies to emails that have no account.
    if login_attempts.recent_failures(conn, email, now - LOCKOUT_WINDOW) >= LOCKOUT_THRESHOLD:
        return LoginResult(locked=True)

    user = users.get_by_email(conn, email)
    if user is None:
        verify_password(_DUMMY_HASH, password)  # same cost as a real check; result ignored
        ok = False
    else:
        ok = verify_password(user["password_hash"], password)

    login_attempts.record(conn, email, ok, now)
    if not ok:
        return LoginResult()

    # If the recommended Argon2 parameters were raised since this hash was made, upgrade it
    # now, the only moment we have the plain password.
    if _hasher.check_needs_rehash(user["password_hash"]):
        users.set_password_hash(conn, user["id"], hash_password(password))
    login_attempts.prune(conn, now - ATTEMPT_RETENTION)
    return LoginResult(user=user)


# ---- CSRF ---------------------------------------------------------------------------------------

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")


async def csrf_protect(request: Request) -> None:
    """App-wide dependency: every state-changing request must prove it came from our pages.

    The attack: an evil page auto-submits a hidden form to /decks/7/delete; the browser
    attaches the user's Recall cookie, so the request looks genuine. The defence (the
    "synchronizer token" pattern): our pages carry a random per-session token that the evil
    page cannot read, and we reject any POST that doesn't echo it back. SameSite=Lax cookies
    block most of this already; the token is the standard second layer.
    """
    if request.method not in _UNSAFE_METHODS:
        return

    expected = request.session.get("csrf_token")
    # fetch() sends it as a header; HTML forms as a hidden field. A JSON request must use the
    # header: we never look for the token inside a JSON body.
    provided = request.headers.get("x-csrf-token")
    if provided is None and request.headers.get("content-type", "").startswith(_FORM_TYPES):
        provided = (await request.form()).get("csrf_token")  # cached; the route re-reads it

    if not (
        isinstance(expected, str)
        and isinstance(provided, str)
        # Constant-time comparison: timing can't reveal how many leading characters matched.
        and secrets.compare_digest(expected.encode(), provided.encode())
    ):
        raise AppError(
            403,
            "csrf_failed",
            "This form expired or didn't come from Recall. Reload the page and try again.",
        )


# ---- Who is logged in ------------------------------------------------------------------


def current_user_optional(
    request: Request, conn: Connection = Depends(get_conn)
) -> dict[str, Any] | None:
    """The logged-in user, or None. The session holds only an id; the row is re-read every
    request, so a deleted account is logged out immediately."""
    user_id = session_user_id(request)
    if user_id is None:
        return None
    user = users.get_by_id(conn, user_id)
    if user is None:
        end_session(request)
        return None
    request.state.user = user  # for templates (navigation bar)
    request.state.user_id = user["id"]  # for the access log and Cache-Control: no-store
    return user


def require_user(user: dict[str, Any] | None = Depends(current_user_optional)) -> dict[str, Any]:
    """For HTML pages: logged-out visitors are redirected to /login."""
    if user is None:
        raise LoginRequired
    return user


def require_api_user(
    user: dict[str, Any] | None = Depends(current_user_optional),
) -> dict[str, Any]:
    """For /api routes: a 401 JSON error, never a redirect to an HTML page that our
    JavaScript could do nothing with."""
    if user is None:
        raise AppError(401, "not_authenticated", "Please log in again.")
    return user


# ---- Input guard ------------------------------------------------------------------------------


async def reject_nul_bytes(request: Request) -> None:
    """App-wide dependency, found on attack day: refuse any request carrying a NUL byte.

    PostgreSQL TEXT can't store "\x00", so a NUL in any form field or query parameter (a deck
    name, a search, even a login email, which is written to login_attempts) used to crash the
    request with a 500. Rejecting it once, here, covers every field, including future ones.
    Uploaded files are not checked here: the CSV parser rejects NUL itself, with a row-level
    message.
    """
    values: list[str] = [request.url.path, *request.query_params.values()]
    if request.method in _UNSAFE_METHODS and request.headers.get("content-type", "").startswith(
        _FORM_TYPES
    ):
        values += [v for v in (await request.form()).values() if isinstance(v, str)]
    if any("\x00" in value for value in values):
        raise AppError(
            400,
            "invalid_characters",
            "Your input contains an invisible control character (NUL). Remove it and try again.",
        )
