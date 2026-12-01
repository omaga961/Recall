"""Creates the FastAPI application.

So far: the connection-pool lifespan and the health endpoint. Middleware, routers and
templates arrive in later phases (see IMPLEMENTATION_PLAN.md §13).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import database_is_up, pool


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # wait=False: the app starts even if the database is briefly unreachable, so /healthz can
    # report 503 instead of the process crash-looping.
    pool.open(wait=False)
    try:
        yield
    finally:
        pool.close()


def create_app() -> FastAPI:
    # Interactive API docs are a development aid; in production they would only advertise
    # the attack surface, so they are switched off.
    docs_enabled = not settings.is_production
    app = FastAPI(
        title="Recall",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    @app.get("/healthz")
    def healthz(db_ok: bool = Depends(database_is_up)) -> JSONResponse:
        # Public. Render's health check calls this: 503 means "database", a timeout means "app".
        if not db_ok:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    return app


app = create_app()
