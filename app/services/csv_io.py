"""CSV import and export (spec F8). Pure functions: bytes/cards in, cards/text/errors out.

Always the csv module, never split(","): it handles commas, quotes and line breaks inside
cells. The uploaded file is only ever parsed as text here, never executed or written to disk.
"""

import csv
import io
import re
from dataclasses import dataclass, field

from app.validation import CARD_BACK_MAX, CARD_FRONT_MAX, CARD_HINT_MAX, normalize_text

MAX_BYTES = 1024 * 1024  # 1 MB
MAX_ROWS = 1000
HEADER = ("front", "back", "hint")

# A cell starting with one of these is run as a formula by Excel/Sheets ("CSV injection"),
# e.g. =HYPERLINK("http://evil", "click"). On export such cells get a leading apostrophe,
# which spreadsheets show as plain text.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

Card = tuple[str, str, str | None]  # front, back, hint


@dataclass
class ParseResult:
    rows: list[Card] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _fail(message: str) -> ParseResult:
    return ParseResult(errors=[message])


def _row_problems(front: str, back: str, hint: str | None) -> list[str]:
    problems = []
    if not front:
        problems.append("front is empty")
    elif len(front) > CARD_FRONT_MAX:
        problems.append(f"front is longer than {CARD_FRONT_MAX:,} characters")
    if not back:
        problems.append("back is empty")
    elif len(back) > CARD_BACK_MAX:
        problems.append(f"back is longer than {CARD_BACK_MAX:,} characters")
    if hint and len(hint) > CARD_HINT_MAX:
        problems.append(f"hint is longer than {CARD_HINT_MAX:,} characters")
    return problems


def _sentence(problems: list[str]) -> str:
    # "front is empty. Back is longer than 2,000 characters."
    parts = [problems[0]] + [p[0].upper() + p[1:] for p in problems[1:]]
    return ". ".join(parts) + "."


def parse_csv(raw: bytes) -> ParseResult:
    """Parse an uploaded file. All or nothing: if anything is wrong, `rows` is empty and
    `errors` lists every problem, with spreadsheet row numbers (the header is row 1)."""
    try:
        # utf-8-sig also removes the byte-order mark Excel puts at the start of the file.
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _fail("The file isn't UTF-8 text. Save it as “CSV UTF-8” and try again.")
    if "\x00" in text:  # binary data that happens to decode (e.g. UTF-16, a renamed program)
        return _fail("The file isn't UTF-8 text. Save it as “CSV UTF-8” and try again.")
    if not text.strip():
        return _fail("The file is empty.")

    # newline="" lets the csv module see the line breaks inside quoted cells itself.
    records = csv.reader(io.StringIO(text, newline=""))
    try:
        header = [name.strip().lower() for name in next(records)]
        for name in ("front", "back"):
            if header.count(name) > 1:
                return _fail(f"The column “{name}” appears more than once.")
        if "front" not in header or "back" not in header:
            return _fail("The header row must include front and back columns.")
        columns = {name: header.index(name) for name in HEADER if name in header}

        result = ParseResult()
        data_rows = 0
        for row_number, record in enumerate(records, start=2):
            if not any(cell.strip() for cell in record):
                continue  # blank lines are not cards
            data_rows += 1
            if data_rows > MAX_ROWS:
                return _fail(
                    f"The file has more than {MAX_ROWS:,} cards. Split it into smaller files."
                )

            def cell(name: str, record: list[str] = record) -> str:
                index = columns.get(name)
                return (
                    normalize_text(record[index])
                    if index is not None and index < len(record)
                    else ""
                )

            front, back, hint = cell("front"), cell("back"), cell("hint") or None
            if problems := _row_problems(front, back, hint):
                result.errors.append(f"Row {row_number}: {_sentence(problems)}")
            else:
                result.rows.append((front, back, hint))
    except csv.Error as exc:
        return _fail(f"The file couldn't be read as CSV ({exc}).")

    if result.errors:
        result.rows = []
    elif not result.rows:
        return _fail("The file has a header row but no cards.")
    return result


def _defuse(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA_START) else value


def to_csv(cards: list[Card]) -> str:
    """The deck as CSV text: a UTF-8 byte-order mark (so Excel shows accents, Arabic and
    emoji correctly), the header front,back,hint, then one row per card."""
    out = io.StringIO()
    writer = csv.writer(out)  # QUOTE_MINIMAL and \r\n line endings, as spreadsheets expect
    writer.writerow(HEADER)
    for front, back, hint in cards:
        writer.writerow([_defuse(front), _defuse(back), _defuse(hint or "")])
    return "﻿" + out.getvalue()


def safe_filename(deck_name: str) -> str:
    """A download name that can't contain path tricks or header-breaking characters."""
    kept = re.sub(r"[^A-Za-z0-9 _-]", "", deck_name)
    name = re.sub(r"\s+", "_", kept.strip())[:60].strip("_-")
    return name or "deck"
