"""Creates the FastAPI application.

P0 keeps this minimal: a health endpoint only. Middleware, routers, templates and the
database pool are added in later phases (see IMPLEMENTATION_PLAN.md §13).
"""

from fastapi import FastAPI

from app.config import settings


def create_app() -> FastAPI:
    # Interactive API docs are a development aid; in production they would only advertise
    # the attack surface, so they are switched off.
    docs_enabled = not settings.is_production
    app = FastAPI(
        title="Recall",
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        # P3 extends this to run `SELECT 1` and return 503 when the database is unreachable.
        return {"status": "ok"}

    return app


app = create_app()
