"""Jinja2 setup and the one function every page uses to render.

Autoescaping is on for .html templates (Jinja2Templates' default), so any user text placed in
a page is shown as text: <script> renders as &lt;script&gt;. Never use |safe on user data.
"""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import Response

from app.sessions import ensure_csrf_token, pop_flashes

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=TEMPLATES_DIR)


def base_context(request: Request) -> dict[str, Any]:
    """Values every template can rely on."""
    return {
        "current_user": getattr(request.state, "user", None),
        "csrf_token": ensure_csrf_token(request),
        "flashes": pop_flashes(request),
        "request_id": getattr(request.state, "request_id", ""),
    }


def render(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request, name, {**base_context(request), **(context or {})}, status_code=status_code
    )
