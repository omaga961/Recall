"""One error shape for the whole app.

- API routes (/api/...) answer with JSON: {"error": {"code": "...", "message": "..."}}.
  Our own JavaScript calls them and needs machine-readable codes, never an HTML page.
- Page routes answer with a styled HTML page. Users never see a stack trace.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.templating import render

# Default machine-readable code and human message for statuses raised without our own code.
_DEFAULTS: dict[int, tuple[str, str]] = {
    400: ("bad_request", "That request wasn't valid."),
    401: ("not_authenticated", "Please log in."),
    403: ("forbidden", "You can't do that."),
    404: ("not_found", "That page doesn't exist."),
    405: ("method_not_allowed", "That method isn't allowed here."),
    413: ("payload_too_large", "That upload is too large."),
    429: ("rate_limited", "Too many requests. Please wait a little and try again."),
    500: ("internal_error", "Something went wrong on our side."),
    503: ("unavailable", "This service is temporarily unavailable."),
}


class AppError(Exception):
    """An expected failure with a status, a stable code for JS, and a message for people."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class LoginRequired(Exception):
    """Raised by require_user on a page route when nobody is logged in."""


def is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def defaults_for(status_code: int) -> tuple[str, str]:
    return _DEFAULTS.get(status_code, ("error", "Something went wrong."))


def json_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status_code)


def error_response(request: Request, status_code: int, code: str, message: str) -> Response:
    """JSON for API paths, an HTML error page for everything else."""
    if is_api(request):
        return json_error(status_code, code, message)
    template = "404.html" if status_code == 404 else "error.html"
    return render(
        request,
        template,
        {"status_code": status_code, "message": message},
        status_code=status_code,
    )


async def _http_exception(request: Request, exc: StarletteHTTPException) -> Response:
    code, message = defaults_for(exc.status_code)
    response = error_response(request, exc.status_code, code, message)
    if exc.headers:  # e.g. Allow on 405
        response.headers.update(exc.headers)
    return response


async def _validation_error(request: Request, _exc: RequestValidationError) -> Response:
    # FastAPI's default is a 422 with internal field paths; the spec's API contract is a 400.
    return error_response(request, 400, "invalid_request", "That request wasn't valid.")


async def _app_error(request: Request, exc: AppError) -> Response:
    return error_response(request, exc.status_code, exc.code, exc.message)


async def _login_required(_request: Request, _exc: LoginRequired) -> Response:
    # 303 See Other: the browser follows it with a GET, whatever the original method was.
    return RedirectResponse("/login", status_code=303)


def register_error_handlers(app: FastAPI) -> None:
    """Unhandled exceptions (500s) are handled in RequestContextMiddleware instead, so they can
    be logged with the request id and still pass through the security-headers middleware."""
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(LoginRequired, _login_required)
