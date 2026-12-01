"""Spec §15 row 2 and §24: "No SQL built from strings anywhere". This scans every Python
file in the project, tests included, so the rule can't quietly erode."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SQL_WORDS = ("select ", "insert ", "update ", "delete ", " from ", " where ", "create ", "drop ")


def _string_built_sql(tree: ast.AST) -> list[int]:
    """Lines where an f-string, % or + builds text that looks like SQL and is passed to a
    call named execute(...)."""
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "execute"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        built = isinstance(first, ast.JoinedStr) or (
            isinstance(first, ast.BinOp) and isinstance(first.op, (ast.Mod, ast.Add))
        )
        if built and any(word in ast.unparse(first).lower() for word in SQL_WORDS):
            hits.append(node.lineno)
    return hits


def test_no_sql_is_built_from_strings_anywhere():
    offenders = []
    for path in sorted(ROOT.glob("**/*.py")):
        if ".venv" in path.parts:
            continue
        lines = _string_built_sql(ast.parse(path.read_text(encoding="utf-8")))
        offenders += [f"{path.relative_to(ROOT)}:{line}" for line in lines]
    assert offenders == []


def test_the_scanner_catches_the_patterns_it_is_meant_to():
    bad = (
        'conn.execute(f"SELECT * FROM t WHERE id = {x}")\n'
        'conn.execute("DELETE FROM t WHERE id = " + x)'
    )
    good = 'conn.execute("SELECT * FROM t WHERE id = %s", (x,))'
    assert _string_built_sql(ast.parse(bad)) == [1, 2]
    assert _string_built_sql(ast.parse(good)) == []
