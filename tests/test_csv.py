"""CSV import/export (spec F8). The parser and writer are pure functions, written test-first;
the route tests further down use the database."""

import pytest

from app.services.csv_io import MAX_ROWS, parse_csv, safe_filename, to_csv

# --- Parsing ----------------------------------------------------------------------------------


def test_parses_a_simple_file():
    result = parse_csv(
        b"front,back,hint\nWhat is H2O?,Water,chemistry\nCapital of France?,Paris,\n"
    )
    assert result.errors == []
    assert result.rows == [
        ("What is H2O?", "Water", "chemistry"),
        ("Capital of France?", "Paris", None),  # empty hint → None
    ]


def test_hint_column_is_optional_and_header_is_case_insensitive():
    result = parse_csv(b" Front , BACK \nQ,A\n")
    assert result.errors == []
    assert result.rows == [("Q", "A", None)]


def test_extra_columns_are_ignored():
    result = parse_csv(b"id,front,back,notes\n1,Q,A,ignored\n")
    assert result.rows == [("Q", "A", None)]


def test_excel_byte_order_mark_is_handled():
    result = parse_csv("﻿front,back\nQ,A\n".encode())
    assert result.errors == []
    assert result.rows == [("Q", "A", None)]


def test_quoted_commas_quotes_and_line_breaks():
    raw = b'front,back\n"Hello, world","She said ""hi""\nthen left"\n'
    assert parse_csv(raw).rows == [("Hello, world", 'She said "hi"\nthen left', None)]


def test_windows_line_endings():
    assert parse_csv(b"front,back\r\nQ,A\r\n").rows == [("Q", "A", None)]


def test_arabic_and_emoji_survive():
    raw = "front,back\nما هو الماء؟,H2O 💧\n".encode()
    assert parse_csv(raw).rows == [("ما هو الماء؟", "H2O 💧", None)]


def test_blank_lines_are_skipped():
    assert parse_csv(b"front,back\n\nQ,A\n,\n").rows == [("Q", "A", None)]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"", "The file is empty."),
        (b"   \n", "The file is empty."),
        (b"front,back\n", "no cards"),
        (b"question,answer\nQ,A\n", "front and back"),
        (b"front,front,back\nQ,Q,A\n", "more than once"),
        (b"\xff\xfe\x00\x00garbage", "UTF-8"),
        (b"MZ\x90\x00\x03\x00\x00\x00", "UTF-8"),  # the start of a Windows .exe
    ],
    ids=[
        "empty",
        "whitespace",
        "header-only",
        "no-front-back",
        "duplicate-column",
        "binary",
        "exe",
    ],
)
def test_file_level_problems(raw, message):
    result = parse_csv(raw)
    assert result.rows == []
    assert len(result.errors) == 1
    assert message in result.errors[0]


def test_too_many_rows():
    raw = b"front,back\n" + b"Q,A\n" * (MAX_ROWS + 1)
    result = parse_csv(raw)
    assert result.rows == []
    assert "1,000" in result.errors[0]


def test_exactly_the_maximum_is_fine():
    raw = b"front,back\n" + b"Q,A\n" * MAX_ROWS
    assert len(parse_csv(raw).rows) == MAX_ROWS


def test_row_errors_use_spreadsheet_row_numbers_and_nothing_is_returned():
    raw = b"front,back\nGood,Fine\nNo back,\n," + b"x" * 2001 + b"\n" + b"f" * 501 + b",b\n"
    result = parse_csv(raw)
    assert result.rows == []  # all or nothing
    assert result.errors == [
        "Row 3: back is empty.",
        "Row 4: front is empty. Back is longer than 2,000 characters.",
        "Row 5: front is longer than 500 characters.",
    ]


def test_missing_cells_count_as_empty():
    assert parse_csv(b"front,back\nonly front\n").errors == ["Row 2: back is empty."]


# --- Writing ----------------------------------------------------------------------------------


def test_writes_header_and_rows():
    text = to_csv([("Q", "A", "h"), ("Q2", "A2", None)])
    assert text == "﻿front,back,hint\r\nQ,A,h\r\nQ2,A2,\r\n"


def test_cells_that_spreadsheets_would_run_as_formulas_are_defused():
    text = to_csv([('=HYPERLINK("http://evil")', "+1", "@SUM(A1)"), ("-2", "\tx", "fine")])
    assert "'=HYPERLINK" in text and "'+1" in text and "'@SUM" in text
    assert "'-2" in text and "'\tx" in text
    assert ",fine" in text


def test_round_trip_gives_the_same_cards():
    cards = [
        ("Hello, world", 'She said "hi"\nthen left', None),
        ("ما هو الماء؟", "H2O 💧", "chemistry"),
        ("Plain", "Text", "a hint"),
    ]
    assert parse_csv(to_csv(cards).encode("utf-8")).rows == cards


@pytest.mark.parametrize(
    ("name", "filename"),
    [
        ("Biology – Cells", "Biology_Cells"),
        ("../../etc/passwd", "etcpasswd"),
        ('a"b\\c', "abc"),
        ("ما هو", "deck"),
        ("x" * 200, "x" * 60),
    ],
)
def test_safe_filename(name, filename):
    assert safe_filename(name) == filename
