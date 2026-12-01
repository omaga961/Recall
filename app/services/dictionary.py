"""The dictionary helper (spec F6, §13): look a word up in the Free Dictionary API.

The browser calls OUR endpoint, never the API directly, for three reasons:
  1. we cache each word for everyone;
  2. we validate and shape the untrusted response in one trusted place;
  3. if we ever switch to an API that needs a key, the key never reaches the browser.
"""

import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from app.errors import AppError
from app.repo import dictionary as cache

API_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/"
TIMEOUT_SECONDS = 3.0
RETRY_DELAY_SECONDS = 0.5
CACHE_FOR = timedelta(days=30)
DEFINITION_MAX = 300
EXAMPLE_MAX = 200
SOURCE = "Free Dictionary API"

# ASCII letters, hyphen, apostrophe and spaces; must start with a letter; 1–40 characters (D14).
_WORD = re.compile(r"^[a-z][a-z' -]{0,39}$")


# ---- Parsing: the response is untrusted input --------------------------------------------------
# Every field has a default and unknown keys are ignored, so a missing key or an empty list
# can't crash anything. A response of the wrong overall shape fails validation instead.


class _Definition(BaseModel):
    model_config = ConfigDict(extra="ignore")
    definition: str = ""
    example: str | None = None


class _Meaning(BaseModel):
    model_config = ConfigDict(extra="ignore")
    partOfSpeech: str | None = None  # noqa: N815 — the API's own field name
    definitions: list[_Definition] = []


class _Entry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    meanings: list[_Meaning] = []


_ENTRIES = TypeAdapter(list[_Entry])


def _not_found(word: str) -> AppError:
    return AppError(404, "word_not_found", f"No definition found for “{word}”.")


def _unavailable() -> AppError:
    return AppError(
        503,
        "dictionary_unavailable",
        "The dictionary is unavailable right now. You can still type the answer yourself.",
    )


def _cap(text: str, limit: int) -> str:
    text = " ".join(text.split())  # collapse stray whitespace and newlines
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normalize_word(raw: str) -> str:
    """Validate BEFORE any network call: anything odd is a 400 and never reaches the API."""
    word = " ".join(raw.split()).lower()
    if not _WORD.match(word):
        raise AppError(
            400,
            "invalid_word",
            "Look up one word or a short phrase: letters, hyphens, apostrophes and spaces only.",
        )
    return word


def shape(word: str, data: Any) -> dict[str, Any]:
    """Pick the first definition (and the first example in that entry, if any)."""
    try:
        entries = _ENTRIES.validate_python(data)
    except ValidationError:
        raise _unavailable() from None
    if not entries:
        raise _unavailable()

    first = entries[0]
    for meaning in first.meanings:
        for item in meaning.definitions:
            if item.definition.strip():
                example = next(
                    (
                        d.example
                        for m in first.meanings
                        for d in m.definitions
                        if d.example and d.example.strip()
                    ),
                    None,
                )
                return {
                    "word": word,
                    "part_of_speech": meaning.partOfSpeech,
                    "definition": _cap(item.definition, DEFINITION_MAX),
                    "example": _cap(example, EXAMPLE_MAX) if example else None,
                    "source": SOURCE,
                }
    raise _unavailable()  # a "successful" response with no usable definition in it


class DictionaryService:
    def __init__(self, http: httpx.Client, sleep: Callable[[float], None] = time.sleep) -> None:
        self.http = http  # injected, so tests pass a fake transport and never hit the network
        self.sleep = sleep

    def lookup(self, conn: Connection, word: str, now: datetime) -> dict[str, Any]:
        cached = cache.get_fresh(conn, word, now - CACHE_FOR)
        if cached is not None:
            return cached
        result = shape(word, self._fetch(word))
        cache.save(conn, word, result, now)  # only successes are cached (D15)
        return result

    def _fetch(self, word: str) -> Any:
        # quote(safe=""): spaces and apostrophes are percent-encoded, and "/" can't change the path.
        url = API_URL + quote(word, safe="")
        for attempt in (1, 2):
            try:
                response = self.http.get(url, timeout=TIMEOUT_SECONDS)
            except httpx.TransportError:  # includes httpx.TimeoutException
                response = None  # timed out or the network failed: worth one retry

            if response is not None:
                if response.status_code == 404:
                    raise _not_found(word)  # a definite answer: never retried
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:  # not JSON at all
                        raise _unavailable() from None
                if response.status_code < 500:
                    raise _unavailable()  # 4xx other than 404 (e.g. 429): retrying won't help

            if attempt == 1:
                self.sleep(RETRY_DELAY_SECONDS)
        raise _unavailable()
