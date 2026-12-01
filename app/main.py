"""Creates the FastAPI application: logging, middleware, error handling, static files, routes."""

import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.db import database_is_up, pool
from app.errors import register_error_handlers
from app.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.routes import auth, cards, decks, dictionary, generate, pages, study
from app.security import csrf_protect
from app.sessions import SESSION_COOKIE, SESSION_MAX_AGE_SECONDS

STATIC_DIR = Path(__file__).resolve().parent / "static"


def configure_logging() -> None:
    # One line per event on stdout; Render collects stdout as the app's logs. basicConfig is a
    # no-op if logging is already configured (e.g. by pytest), which is what we want in tests.
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # wait=False: the app starts even if the database is briefly unreachable, so /healthz can
    # report 503 instead of the process crash-looping.
    pool.open(wait=False)
    try:
        yield
    finally:
        pool.close()
        dictionary.close_http_client()


def create_app() -> FastAPI:
    configure_logging()
    # No interactive API docs: the JSON API exists only for our own JavaScript, and in
    # production the docs would just advertise the attack surface.
    app = FastAPI(
        title="Recall",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # Applied to EVERY route, so no POST handler can forget the CSRF check. It does
        # nothing for GET/HEAD requests.
        dependencies=[Depends(csrf_protect)],
    )

    # add_middleware wraps what is already there, so the LAST one added runs FIRST.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,  # signs the cookie so it can't be forged or edited
        session_cookie=SESSION_COOKIE,
        max_age=SESSION_MAX_AGE_SECONDS,
        same_site="lax",  # not sent on cross-site POSTs: a first layer against CSRF
        https_only=settings.is_production,  # Secure flag: never sent over plain HTTP
        # HttpOnly is always set by SessionMiddleware: page JavaScript can't read the cookie.
    )
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)

    register_error_handlers(app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/healthz")
    def healthz(db_ok: bool = Depends(database_is_up)) -> JSONResponse:
        # Public. Render's health check calls this: 503 means "database", a timeout means "app".
        if not db_ok:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    app.include_router(pages.router)
    app.include_router(auth.router)
    app.include_router(decks.router)
    app.include_router(cards.router)
    app.include_router(study.router)
    app.include_router(dictionary.router)
    app.include_router(generate.router)
    return app


app = create_app()
