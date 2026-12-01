"""CSRF protection (spec §15 row 5): every state-changing request must carry the token."""

import pytest
from fastapi import Body

from app.main import create_app
from tests.helpers import PASSWORD, csrf_token, register


def test_form_post_without_token_is_rejected(client):
    response = client.post(
        "/login", data={"email": "a@example.com", "password": PASSWORD}, follow_redirects=False
    )
    assert response.status_code == 403
    assert "expired" in response.text


def test_form_post_with_wrong_token_is_rejected(client):
    csrf_token(client)  # the session now has a real token
    response = client.post(
        "/login",
        data={"email": "a@example.com", "password": PASSWORD, "csrf_token": "forged"},
        follow_redirects=False,
    )
    assert response.status_code == 403


def test_logged_in_actions_need_the_token_too(client):
    register(client)
    assert client.post("/logout", follow_redirects=False).status_code == 403
    assert client.get("/dashboard", follow_redirects=False).status_code == 200  # still logged in


def test_token_from_another_session_is_rejected(client, make_client):
    stolen = csrf_token(client)
    attacker = make_client()
    attacker.cookies.clear()
    csrf_token(attacker)
    response = attacker.post(
        "/login", data={"email": "a@example.com", "password": PASSWORD, "csrf_token": stolen}
    )
    assert response.status_code == 403


@pytest.fixture
def json_api(make_client):
    api_app = create_app()

    @api_app.post("/api/ping")
    def ping(payload: dict = Body(...)):
        return {"pong": payload}

    return make_client(api_app)


def test_fetch_without_header_is_rejected(json_api):
    csrf_token(json_api)
    response = json_api.post("/api/ping", json={"csrf_token": "ignored-in-json-bodies"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


def test_fetch_with_header_is_accepted(json_api):
    token = csrf_token(json_api)
    response = json_api.post("/api/ping", json={"a": 1}, headers={"X-CSRF-Token": token})
    assert response.status_code == 200
    assert response.json() == {"pong": {"a": 1}}


def test_non_ascii_token_is_rejected_not_crashing(json_api):
    csrf_token(json_api)
    # httpx needs headers encodable as latin-1, so use a form field for the non-ASCII value.
    response = json_api.post(
        "/login", data={"email": "a@example.com", "password": "x", "csrf_token": "tökén"}
    )
    assert response.status_code == 403


def test_get_requests_need_no_token(client):
    assert client.get("/login").status_code == 200
