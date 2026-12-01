"""Middleware that wraps every request.

Order, from the outside in (see app/main.py):
  SecurityHeaders → RequestContext → BodySizeLimit → (sessions, from P5) → routes

SecurityHeaders is outermost so that every response gets the headers, including the 500 page
that RequestContext builds when a route crashes.
"""

import logging
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.errors import defaults_for, error_response

access_log = logging.getLogger("recall.access")
error_log = logging.getLogger("recall.error")

# Requests larger than this are refused before their body is read. The CSV import (1 MB file
# limit) re-checks the exact file size itself; this guard stops someone streaming 500 MB at us.
MAX_BODY_BYTES = 2 * 1024 * 1024

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",  # no inline scripts, no CDNs: injected <script> can't run
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",  # fetch() only to our own server
        "form-action 'self'",  # forms can't be pointed at another site
        "frame-ancestors 'none'",  # no one may embed us in a frame (clickjacking)
        "base-uri 'self'",
        "object-src 'none'",
    ]
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, hsts: bool = False) -> None:
        super().__init__(app)
        self.hsts = hsts

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        headers = response.headers
        headers["X-Frame-Options"] = "DENY"  # clickjacking, for browsers without CSP
        headers["X-Content-Type-Options"] = "nosniff"  # never guess a file's type
        headers["Referrer-Policy"] = "same-origin"  # don't leak our URLs to other sites
        headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        if self.hsts:
            # Production only: tell browsers to always use HTTPS for this site.
            headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if getattr(request.state, "user_id", None) is not None:
            # Private pages must not be stored anywhere, so after logging out the Back button
            # can't show them again from the browser's cache.
            headers["Cache-Control"] = "no-store"
        return response


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Gives each request a short id, logs one line per request, and turns crashes into 500s."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = uuid.uuid4().hex[:8]
        request.state.request_id = request_id
        started = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            # The traceback goes to the logs, tagged with the request id; the user only sees
            # the id, which they can quote when reporting the problem.
            error_log.exception(
                "unhandled error rid=%s %s %s", request_id, request.method, request.url.path
            )
            code, message = defaults_for(500)
            response = error_response(request, 500, code, message)

        duration_ms = (time.perf_counter() - started) * 1000
        user_id = getattr(request.state, "user_id", None)
        # Path only, never the query string: ?q= holds what the user searched for. No bodies,
        # no headers, so passwords, notes, card text and session cookies never reach the logs.
        access_log.info(
            "%s %s %s %.0fms user=%s rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            user_id if user_id is not None else "-",
            request_id,
        )
        response.headers["X-Request-ID"] = request_id
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        declared = request.headers.get("content-length")
        if declared is not None:
            if not declared.isdigit():
                code, message = defaults_for(400)
                return error_response(request, 400, code, message)
            if int(declared) > MAX_BODY_BYTES:
                code, message = defaults_for(413)
                return error_response(request, 413, code, message)
        return await call_next(request)
