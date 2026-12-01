"""The dictionary helper (spec F6, §13). Tests NEVER call the real API: an httpx
MockTransport replays recorded responses (tests/fixtures/), timeouts and garbage."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.errors import AppError
from app.main import app
from app.routes.dictionary import get_dictionary_service, get_lookup_limiter
from app.services.dictionary import DictionaryService, normalize_word, shape
from app.services.rate_limit import SlidingWindowLimiter
from tests.helpers import make_deck, register, user_id

FIXTURES = Path(__file__).parent / "fixtures"
EPHEMERAL = json.loads((FIXTURES / "dictionary_ephemeral.json").read_text(encoding="utf-8"))
NOT_FOUND = json.loads((FIXTURES / "dictionary_404.json").read_text(encoding="utf-8"))


class FakeAPI:
    """Plays a scripted list of responses (or exceptions) and records every request."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def service(self) -> DictionaryService:
        client = httpx.Client(transport=httpx.MockTransport(self.handler))
        return DictionaryService(client, sleep=self.sleeps.append)


def ok(body=EPHEMERAL) -> httpx.Response:
    return httpx.Response(200, json=body)


def timeout() -> Exception:
    return httpx.ReadTimeout("timed out")


@pytest.fixture
def sara(client, conn):
    register(client)
    return client


@pytest.fixture
def use_api(sara):
    """Install a FakeAPI with the given script; returns it so tests can inspect calls."""

    def _install(*script) -> FakeAPI:
        api = FakeAPI(*script)
        app.dependency_overrides[get_dictionary_service] = api.service
        app.dependency_overrides[get_lookup_limiter] = lambda: limiter
        return api

    limiter = SlidingWindowLimiter(30, timedelta(minutes=1))
    return _install


def lookup(client, word):
    return client.get(f"/api/dictionary/{word}")


# --- Parsing the real recorded response -------------------------------------


def test_real_response_is_shaped_into_a_small_clean_object():
    result = shape("ephemeral", EPHEMERAL)
    assert result == {
        "word": "ephemeral",
        "part_of_speech": "noun",
        "definition": "Something which lasts for a short period of time.",
        "example": None,  # this real entry has no example sentence: that must be fine
        "source": "Free Dictionary API",
    }


def test_first_example_in_the_entry_is_used_and_lengths_are_capped():
    data = [
        {
            "meanings": [
                {"partOfSpeech": "adjective", "definitions": [{"definition": "d" * 400}]},
                {
                    "partOfSpeech": "noun",
                    "definitions": [{"definition": "x", "example": "e" * 250}],
                },
            ]
        }
    ]
    result = shape("word", data)
    assert result["part_of_speech"] == "adjective"
    assert len(result["definition"]) == 300 and result["definition"].endswith("…")
    assert len(result["example"]) == 200 and result["example"].startswith("eee")


@pytest.mark.parametrize(
    "garbage",
    [
        {"foo": 1},  # an object, not a list
        [],  # no entries
        [{"meanings": []}],  # no meanings
        [{"meanings": [{"definitions": [{"definition": "   "}]}]}],  # blank definition
        [{"meanings": [{"definitions": [{"definition": 42}]}]}],  # wrong type
        ["not an object"],
        None,
    ],
)
def test_unexpected_shapes_never_crash(garbage):
    with pytest.raises(AppError) as error:
        shape("word", garbage)
    assert error.value.status_code == 503


# --- Validating the word -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("Ephemeral", "ephemeral"),
        ("  ice   cream ", "ice cream"),
        ("don't", "don't"),
        ("x-ray", "x-ray"),
    ],
)
def test_valid_words_are_normalised(raw, clean):
    assert normalize_word(raw) == clean


@pytest.mark.parametrize(
    "raw", ["", "   ", "a" * 41, "hello123", "<script>", "café", "../etc/passwd", "-dash", "a/b"]
)
def test_invalid_words_are_rejected(raw):
    with pytest.raises(AppError) as error:
        normalize_word(raw)
    assert error.value.status_code == 400


# --- The endpoint -----------------------------------------------------------------


def test_lookup_returns_the_definition_and_caches_it(use_api, sara, conn):
    api = use_api(ok())
    response = lookup(sara, "Ephemeral")
    assert response.status_code == 200
    assert response.json()["definition"] == "Something which lasts for a short period of time."
    assert str(api.requests[0].url) == "https://api.dictionaryapi.dev/api/v2/entries/en/ephemeral"
    row = conn.execute("SELECT word, payload FROM dictionary_cache").fetchone()
    assert row["word"] == "ephemeral" and row["payload"]["source"] == "Free Dictionary API"


def test_cache_hit_makes_no_http_call(use_api, sara):
    api = use_api(ok())
    first = lookup(sara, "ephemeral").json()
    second = lookup(sara, "EPHEMERAL").json()
    assert first == second
    assert len(api.requests) == 1


def test_cache_expires_after_30_days(use_api, sara, clock):
    api = use_api(ok(), ok())
    lookup(sara, "ephemeral")
    clock.advance(days=30, seconds=1)
    lookup(sara, "ephemeral")
    assert len(api.requests) == 2


def test_word_not_found_is_404_and_never_retried(use_api, sara, conn):
    api = use_api(httpx.Response(404, json=NOT_FOUND))
    response = lookup(sara, "xyzzy")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "word_not_found"
    assert "xyzzy" in response.json()["error"]["message"]
    assert len(api.requests) == 1 and api.sleeps == []
    assert conn.execute("SELECT count(*) AS n FROM dictionary_cache").fetchone()["n"] == 0


def test_timeout_is_retried_once_after_half_a_second(use_api, sara):
    api = use_api(timeout(), ok())
    assert lookup(sara, "ephemeral").status_code == 200
    assert len(api.requests) == 2
    assert api.sleeps == [0.5]


def test_two_timeouts_mean_503(use_api, sara):
    api = use_api(timeout(), timeout())
    response = lookup(sara, "ephemeral")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dictionary_unavailable"
    assert len(api.requests) == 2


def test_server_error_then_success(use_api, sara):
    api = use_api(httpx.Response(502), ok())
    assert lookup(sara, "ephemeral").status_code == 200
    assert len(api.requests) == 2


def test_network_down_twice_means_503(use_api, sara):
    use_api(httpx.ConnectError("no route"), httpx.ConnectError("no route"))
    assert lookup(sara, "ephemeral").status_code == 503


def test_upstream_rate_limit_is_not_retried(use_api, sara):
    api = use_api(httpx.Response(429))
    assert lookup(sara, "ephemeral").status_code == 503
    assert len(api.requests) == 1


@pytest.mark.parametrize("body", [b"<html>Bad Gateway</html>", b"", b"{not json"])
def test_garbage_body_means_503_and_is_not_cached(use_api, sara, conn, body):
    use_api(httpx.Response(200, content=body))
    assert lookup(sara, "ephemeral").status_code == 503
    assert conn.execute("SELECT count(*) AS n FROM dictionary_cache").fetchone()["n"] == 0


def test_invalid_word_is_400_without_any_http_call(use_api, sara):
    api = use_api()
    for word in ("hello123", "a" * 41, "%3Cscript%3E"):
        response = lookup(sara, word)
        assert response.status_code == 400, word
        assert response.json()["error"]["code"] == "invalid_word"
    assert api.requests == []


def test_phrases_are_percent_encoded_in_the_api_url(use_api, sara):
    api = use_api(ok())
    lookup(sara, "ice cream")
    assert api.requests[0].url.raw_path == b"/api/v2/entries/en/ice%20cream"


def test_thirty_lookups_per_minute(use_api, sara, clock):
    use_api(*[ok() for _ in range(40)])
    for n in range(30):
        assert lookup(sara, f"word{chr(97 + n % 26)}{'x' * (n // 26)}").status_code == 200
    response = lookup(sara, "ephemeral")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    clock.advance(minutes=1, seconds=1)
    assert lookup(sara, "ephemeral").status_code == 200


def test_lookup_needs_login(client):
    assert lookup(client, "ephemeral").status_code == 401


def test_rate_limiter_window():
    limiter = SlidingWindowLimiter(2, timedelta(seconds=60))
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    assert limiter.allow("u", t0) and limiter.allow("u", t0 + timedelta(seconds=1))
    assert not limiter.allow("u", t0 + timedelta(seconds=2))
    assert limiter.allow("other", t0)  # limits are per key
    assert limiter.allow("u", t0 + timedelta(seconds=60))  # the first hit slid out


# --- The form -----------------------------------------------------------------


def test_add_card_form_has_look_up_and_credits_the_source(sara, conn):
    deck = make_deck(conn, user_id(conn))
    page = sara.get(f"/decks/{deck}").text
    assert "data-lookup-button" in page
    assert "Definitions from Free Dictionary API" in page
    assert '<script src="/static/js/lookup.js" defer></script>' in page


def test_every_request_uses_the_three_second_timeout(use_api, sara):
    api = use_api(timeout(), ok())
    lookup(sara, "ephemeral")
    for request in api.requests:
        assert request.extensions["timeout"]["read"] == 3.0
        assert request.extensions["timeout"]["connect"] == 3.0


def test_apostrophes_are_percent_encoded_too(use_api, sara):
    api = use_api(ok())
    lookup(sara, "don't")
    assert api.requests[0].url.raw_path == b"/api/v2/entries/en/don%27t"
