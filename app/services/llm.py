"""The only place that talks to the LLM provider.

Everything else depends on the small LLMClient interface, so tests swap in a fake that
returns canned strings (including broken ones) and the real API is never called in CI.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import anthropic

PROMPT_FILE = Path(__file__).resolve().parent.parent / "ai" / "prompt.txt"
SYSTEM_PROMPT = PROMPT_FILE.read_text(encoding="utf-8")

TIMEOUT_SECONDS = 30.0
# Room for 20 cards at their maximum lengths plus the model's reasoning; a cap so one
# request can never run up an unbounded bill.
MAX_OUTPUT_TOKENS = 8000

STRICT_REMINDER = (
    "Your previous answer was not valid JSON in the required shape. Reply with ONLY the JSON "
    'object {"cards": [{"front": "...", "back": "..."}]}: no prose, no code fences.'
)

# Structured outputs: the API constrains the reply to this JSON Schema. That makes bad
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


class AnthropicLLM:
    def __init__(self, api_key: str, model: str, client: Any = None) -> None:
        self.model = model
        # max_retries=0: the SDK would otherwise retry timeouts twice, stretching one
        # generation to 90 s. We allow one call within 30 s, plus the single "invalid output"
        # retry the spec asks for.
        self.client = client or anthropic.Anthropic(
            api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0
        )

    def generate(self, notes: str, strict: bool) -> LLMResult:
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": notes_message(notes, strict)}],
                output_config={
                    "effort": "low",  # a simple extraction task: don't pay for deep reasoning
                    "format": {"type": "json_schema", "schema": CARDS_SCHEMA},
                },
            )
        except anthropic.APIError as exc:  # connection, timeout and HTTP-status errors
            raise LLMUnavailable(type(exc).__name__) from exc

        # A refusal, or a reply cut off at max_tokens, has no usable JSON: returning empty
        # text makes the generator treat it as invalid output (and retry once).
        text = ""
        if response.stop_reason not in ("refusal", "max_tokens"):
            text = next((b.text for b in response.content if b.type == "text"), "")
        return LLMResult(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
