"""Input rules for user-written content. Pure functions: text in → cleaned value + errors out.

The database enforces the same limits with CHECK constraints; these give friendly messages
first, and the database is the backstop if any code path ever skips them.
"""

from dataclasses import dataclass, field

DECK_NAME_MAX = 80
DECK_DESCRIPTION_MAX = 300


@dataclass
class DeckInput:
    name: str
    description: str
    errors: dict[str, str] = field(default_factory=dict)


CARD_FRONT_MAX = 500
CARD_BACK_MAX = 2000
CARD_HINT_MAX = 200
SEARCH_MAX = 200


@dataclass
class CardInput:
    front: str
    back: str
    hint: str | None
    errors: dict[str, str] = field(default_factory=dict)


def normalize_text(value: str) -> str:
    """Browsers submit textarea line breaks as \\r\\n. Store plain \\n so a line break counts
    as one character against the limits, then trim the ends (inner breaks are kept)."""
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def clean_card(front: str, back: str, hint: str = "") -> CardInput:
    card = CardInput(
        front=normalize_text(front),
        back=normalize_text(back),
        hint=normalize_text(hint) or None,  # an empty hint is stored as NULL ("no hint")
    )
    if not card.front:
        card.errors["front"] = "Write the question or prompt for the front."
    elif len(card.front) > CARD_FRONT_MAX:
        card.errors["front"] = f"Keep the front to {CARD_FRONT_MAX} characters or fewer."
    if not card.back:
        card.errors["back"] = "Write the answer for the back."
    elif len(card.back) > CARD_BACK_MAX:
        card.errors["back"] = f"Keep the back to {CARD_BACK_MAX} characters or fewer."
    if card.hint and len(card.hint) > CARD_HINT_MAX:
        card.errors["hint"] = f"Keep the hint to {CARD_HINT_MAX} characters or fewer."
    return card


def parse_page(raw: str | None) -> int:
    """?page= from the URL. Anything that isn't a positive whole number means page 1; the
    caller clamps numbers past the last page. Never an error page (D6)."""
    if raw is None or not raw.strip().isdigit():
        return 1
    return max(1, int(raw))


def clean_search(raw: str | None) -> str | None:
    text = (raw or "").strip()[:SEARCH_MAX]
    return text or None


def clean_deck(name: str, description: str) -> DeckInput:
    # Surrounding whitespace is never meaningful in a name; "   " therefore counts as empty.
    deck = DeckInput(name=name.strip(), description=description.strip())
    if not deck.name:
        deck.errors["name"] = "Give your deck a name."
    elif len(deck.name) > DECK_NAME_MAX:
        deck.errors["name"] = f"Keep the name to {DECK_NAME_MAX} characters or fewer."
    if len(deck.description) > DECK_DESCRIPTION_MAX:
        deck.errors["description"] = (
            f"Keep the description to {DECK_DESCRIPTION_MAX} characters or fewer."
        )
    return deck
