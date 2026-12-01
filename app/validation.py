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
