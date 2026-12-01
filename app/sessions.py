"""What lives in the session cookie, and the only functions that touch it.

The cookie is signed with SECRET_KEY (Starlette's SessionMiddleware), so users can read it
but cannot change it. It holds exactly three things:
  - user_id:    who is logged in (never their email, password or anything else)
  - csrf_token: the per-session secret every POST must echo back (spec §15, "CSRF")
  - flashes:    one-off messages to show on the next page ("You've been logged out.")
"""

import secrets

from starlette.requests import Request

SESSION_COOKIE = "recall_session"
SESSION_MAX_AGE_SECONDS = 14 * 24 * 60 * 60  # two weeks, then log in again


def has_session(request: Request) -> bool:
    # False for responses built outside SessionMiddleware (e.g. the crash page).
    return "session" in request.scope


def session_user_id(request: Request) -> int | None:
    value = request.session.get("user_id") if has_session(request) else None
    return value if isinstance(value, int) else None


def ensure_csrf_token(request: Request) -> str:
    """The session's CSRF token, created on first use (also for logged-out visitors, so the
    login and register forms are protected too)."""
    if not has_session(request):
        return ""
    token = request.session.get("csrf_token")
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)  # 256 bits from the OS's secure random source
        request.session["csrf_token"] = token
    return token


def start_user_session(request: Request, user_id: int) -> None:
    """Log a user in with a fresh session.

    clear() drops everything from before login, including the old CSRF token, so nothing an
    attacker may have seen or planted before login carries over ("a new session on login").
    """
    request.session.clear()
    request.session["user_id"] = user_id
    request.session["csrf_token"] = secrets.token_urlsafe(32)


def end_session(request: Request) -> None:
    request.session.clear()


def flash(request: Request, message: str) -> None:
    request.session["flashes"] = [*request.session.get("flashes", []), message]


def pop_flashes(request: Request) -> list[str]:
    if not has_session(request):
        return []
    return request.session.pop("flashes", [])
