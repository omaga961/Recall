"""The only place that talks to the LLM provider.

Everything else depends on the small LLMClient interface, so tests swap in a fake that
returns canned strings (including broken ones) and the real API is never called in CI.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

PROMPT_FILE = Path(__file__).resolve().parent.parent / "ai" / "prompt.txt"
SYSTEM_PROMPT = PROMPT_FILE.read_text(encoding="utf-8")

API_URL = "https://openrouter.ai/api/v1/chat/completions"
TIMEOUT_SECONDS = 30.0
# Room for 20 cards at their maximum lengths plus the model's reasoning; a cap so one
# request can never run up an unbounded bill.
MAX_OUTPUT_TOKENS = 8000

STRICT_REMINDER = (
    "Your previous answer was not valid JSON in the required shape. Reply with ONLY the JSON "
    'object {"cards": [{"front": "...", "back": "..."}]}: no prose, no code fences.'
)

# Structured outputs: a model that supports them is held to this JSON Schema. That makes bad
# output much less likely, not impossible, so the generator still validates everything.
CARDS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"front": {"type": "string"}, "back": {"type": "string"}},
                "required": ["front", "back"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["cards"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class LLMResult:
    text: str  # the model's raw answer; untrusted until validated
    input_tokens: int
    output_tokens: int


class LLMUnavailable(Exception):
    """Timeout, network failure, bad key, rate limit, provider error: anything that means
    "no answer", as opposed to "a bad answer"."""


class LLMClient(Protocol):
    def generate(self, notes: str, strict: bool) -> LLMResult: ...


def notes_message(notes: str, strict: bool) -> str:
    # The notes go between delimiters. A notes text that contains its own "</notes>" can't
    # close the block early: the tag is broken up so it reads as plain text.
    safe = notes.replace("</notes>", "< /notes>")
    message = f"<notes>\n{safe}\n</notes>"
    return f"{message}\n\n{STRICT_REMINDER}" if strict else message


class OpenRouterLLM:
    """OpenRouter's OpenAI-compatible chat API (D34). With a ":free" model, or the
    "openrouter/free" router that picks one, a generation costs nothing."""

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.model = model
        # One call within 30 s and no automatic retries: the only retry is the single
        # "invalid output" retry the spec asks for, made by the generator.
        self.client = client or httpx.Client(timeout=TIMEOUT_SECONDS)

    def generate(self, notes: str, strict: bool) -> LLMResult:
        payload = {
            "model": self.model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": notes_message(notes, strict)},
            ],
            # Models that support structured outputs are held to the schema; others ignore
            # it and rely on the prompt. Either way the generator validates the reply.
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "cards", "strict": True, "schema": CARDS_SCHEMA},
            },
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "Recall"}
        try:
            response = self.client.post(API_URL, json=payload, headers=headers)
            response.raise_for_status()  # bad key, rate limit (free models: per day), 5xx
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:  # network, timeout, status, non-JSON
            raise LLMUnavailable(type(exc).__name__) from exc

        # OpenRouter can answer 200 with an error object when the upstream provider fails.
        if not isinstance(body, dict) or "error" in body or not body.get("choices"):
            raise LLMUnavailable("ProviderError")

        choice = body["choices"][0]
        # A reply cut off at max_tokens, or blocked by a content filter, has no usable JSON:
        # empty text makes the generator treat it as invalid output (and retry once).
        text = ""
        if choice.get("finish_reason") not in ("length", "content_filter"):
            text = (choice.get("message") or {}).get("content") or ""
        usage = body.get("usage") or {}
        return LLMResult(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )
