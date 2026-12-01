"""The application shell: pages, security headers, error handling, logging, templates."""

import dataclasses
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import create_app
from app.templating import templates


@pytest.fixture
def web(client) -> TestClient:
    # Pages look up the logged-in user, so they need the test database.
    return client


@pytest.fixture
def crashing() -> TestClient:
    """A fresh app with routes that fail on purpose."""
    test_app: FastAPI = create_app()

    @test_app.get("/boom")
    def boom():
        raise RuntimeError("database password is hunter2")  # must never reach the user

    @test_app.get("/api/boom")
    def api_boom():
        raise RuntimeError("kaboom")

    @test_app.get("/api/echo")
    def echo(n: int):
        return {"n": n}

    return TestClient(test_app)


SECURITY_HEADERS = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
}


def assert_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get(name) == value, name
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "script-src 'self'" in csp


# --- Pages -------------------------------------------------------------------------------


def test_landing_page(web):
    response = web.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert '<html lang="en">' in body
    assert "<title>Recall · remember what you study</title>" in body
    assert 'href="/register"' in body
    assert 'href="/login"' in body
    assert '<main id="main"' in body


def test_pages_have_no_inline_scripts_or_styles(web):
    # The CSP forbids inline script and style, so pages must not depend on them.
    body = web.get("/").text
    assert "<script>" not in body
    assert " style=" not in body
    assert "onclick" not in body


def test_static_css_is_served(web):
    response = web.get("/static/css/app.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert "--accent" in response.text


# --- Security headers ----------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/static/css/app.css", "/no-such-page", "/api/nope"])
def test_security_headers_on_every_response(web, path):
    assert_security_headers(web.get(path))


def test_security_headers_on_crash_page(crashing):
    assert_security_headers(crashing.get("/boom"))


def test_hsts_only_in_production(web, make_client, monkeypatch):
    assert "strict-transport-security" not in web.get("/").headers

    production = dataclasses.replace(
        main_module.settings, app_env="production", secret_key="k" * 48
    )
    monkeypatch.setattr(main_module, "settings", production)
    response = make_client(create_app()).get("/")
    assert response.headers["strict-transport-security"].startswith("max-age=")


# --- Errors ----------------------------------------------------------------------------------


def test_unknown_page_gets_the_custom_404(web):
    response = web.get("/no-such-page")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Page not found" in response.text
    assert "Go home" in response.text


def test_unknown_api_path_gets_a_json_404(web):
    response = web.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "That page doesn't exist."}
    }


def test_crash_shows_friendly_500_with_request_id_and_no_traceback(crashing, caplog):
    with caplog.at_level(logging.ERROR, logger="recall.error"):
        response = crashing.get("/boom")

    assert response.status_code == 500
    request_id = response.headers["x-request-id"]
    body = response.text
    assert request_id in body
    assert "Something went wrong" in body
    for leak in ("Traceback", "RuntimeError", "hunter2"):
        assert leak not in body

    # The full traceback is in the logs, findable by the same id.
    record = next(r for r in caplog.records if r.name == "recall.error")
    assert request_id in record.getMessage()
    assert record.exc_info is not None


def test_api_crash_returns_json_500(crashing):
    response = crashing.get("/api/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "kaboom" not in response.text


def test_api_validation_errors_are_400_not_422(crashing):
    response = crashing.get("/api/echo", params={"n": "abc"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


def test_method_not_allowed(web):
    assert web.post("/").status_code == 405


def test_oversized_body_is_rejected_before_parsing(web):
    response = web.post("/", content=b"x" * (2 * 1024 * 1024 + 1))
    assert response.status_code == 413


# --- Request ids and logging -------------------------------------------------------------------


def test_every_response_has_a_unique_request_id(web):
    ids = {web.get("/").headers["x-request-id"] for _ in range(5)}
    assert len(ids) == 5
    assert all(len(i) == 8 for i in ids)


def test_access_log_has_one_line_without_query_string(web, caplog):
    with caplog.at_level(logging.INFO, logger="recall.access"):
        response = web.get("/", params={"q": "my secret search"})

    lines = [r.getMessage() for r in caplog.records if r.name == "recall.access"]
    assert len(lines) == 1
    line = lines[0]
    assert line.startswith("GET / 200 ")
    assert f"rid={response.headers['x-request-id']}" in line
    assert "user=-" in line
    assert "secret" not in line


# --- Template macros ----------------------------------------------------------------------------


def render_macro(call: str, **context) -> str:
    source = '{% from "_macros.html" import field, textarea, csrf_field with context %}' + call
    return templates.env.from_string(source).render(**context)


def test_field_links_error_to_input_for_screen_readers():
    html = render_macro('{{ field("email", "Email", "a@b.c", error="Bad email") }}')
    assert 'aria-describedby="f-email-error"' in html
    assert 'aria-invalid="true"' in html
    assert '<label for="f-email">Email</label>' in html
    assert 'id="f-email-error">Bad email</p>' in html


def test_password_values_are_never_echoed_back():
    html = render_macro('{{ field("password", "Password", "hunter2", type="password") }}')
    assert "hunter2" not in html


def test_field_values_are_escaped():
    html = render_macro('{{ field("name", "Name", value) }}', value='"><script>alert(1)</script>')
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_extra_attributes_are_rendered():
    html = render_macro('{{ field("email", "Email", type="email", required=True, maxlength=254) }}')
    assert " required" in html
    assert 'maxlength="254"' in html


def test_csrf_field_uses_the_token_from_context():
    html = render_macro("{{ csrf_field() }}", csrf_token="tok123")
    assert html == '<input type="hidden" name="csrf_token" value="tok123">'
