"""The migration runner (spec §12)."""

from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app.migrate import MIGRATIONS_DIR, main, migrate


def scoped_url(base_url: str, schema: str) -> str:
    # Every connection made with this URL creates and looks up tables inside `schema`.
    return make_conninfo(base_url, options=f"-c search_path={schema}")


def tables_in(url: str, schema: str) -> set[str]:
    with psycopg.connect(url) as c:
        rows = c.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (schema,)
        ).fetchall()
    return {r[0] for r in rows}


def versions_in(url: str) -> list[str]:
    with psycopg.connect(url) as c:
        return [r[0] for r in c.execute("SELECT version FROM schema_migrations ORDER BY version")]


def test_all_migrations_were_applied_to_the_test_database(test_db_url):
    expected = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    assert versions_in(test_db_url) == expected
    assert len(expected) >= 4


def test_running_twice_applies_nothing_the_second_time(test_db_url):
    messages: list[str] = []
    assert migrate(test_db_url, out=messages.append) == []
    assert messages == ["nothing to apply"]


def test_fresh_schema_gets_every_table(test_db_url, scratch_schema):
    url = scoped_url(test_db_url, scratch_schema)
    applied = migrate(url, out=lambda _m: None)
    assert applied == sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    assert tables_in(test_db_url, scratch_schema) == {
        "schema_migrations",
        "users",
        "decks",
        "cards",
        "reviews",
        "ai_generations",
        "dictionary_cache",
        "login_attempts",
    }


def test_files_run_in_name_order_and_non_sql_files_are_ignored(
    test_db_url, scratch_schema, tmp_path: Path
):
    (tmp_path / "0010_second.sql").write_text("ALTER TABLE t ADD COLUMN b INT;")
    (tmp_path / "0002_first.sql").write_text("CREATE TABLE t (a INT);")
    (tmp_path / "README.md").write_text("not a migration")
    url = scoped_url(test_db_url, scratch_schema)

    assert migrate(url, tmp_path, out=lambda _m: None) == ["0002_first.sql", "0010_second.sql"]


def test_failed_migration_leaves_nothing_half_applied(test_db_url, scratch_schema, tmp_path: Path):
    (tmp_path / "0001_good.sql").write_text("CREATE TABLE good (id INT);")
    # The first statement would succeed on its own; the second fails, so both must be undone.
    (tmp_path / "0002_bad.sql").write_text(
        "CREATE TABLE half_done (id INT);\nSELECT * FROM table_that_does_not_exist;"
    )
    url = scoped_url(test_db_url, scratch_schema)

    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(url, tmp_path, out=lambda _m: None)

    assert tables_in(test_db_url, scratch_schema) == {"schema_migrations", "good"}
    assert versions_in(url) == ["0001_good.sql"]  # the bad file was not recorded

    # After fixing the file, a rerun applies only what is still pending.
    (tmp_path / "0002_bad.sql").write_text("CREATE TABLE half_done (id INT);")
    assert migrate(url, tmp_path, out=lambda _m: None) == ["0002_bad.sql"]


def test_cli_exits_non_zero_on_failure(test_db_url, scratch_schema, tmp_path: Path, capsys):
    (tmp_path / "0001_broken.sql").write_text("THIS IS NOT SQL;")
    url = scoped_url(test_db_url, scratch_schema)

    code = main(["--database-url", url, "--migrations-dir", str(tmp_path)])

    assert code == 1
    assert "migration failed" in capsys.readouterr().err


def test_cli_exits_zero_when_up_to_date(test_db_url, capsys):
    assert main(["--database-url", test_db_url]) == 0
    assert "nothing to apply" in capsys.readouterr().out
