"""Public landing page and the (for now minimal) dashboard."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.responses import Response

from app.security import current_user_optional, require_user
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
def dashboard(request: Request, user: dict[str, Any] = Depends(require_user)) -> Response:
    # The real dashboard (tiles, chart, decks) is built in P9.
    return render(request, "dashboard.html", {"user": user})
