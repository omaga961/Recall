"""A small migration runner: `python -m app.migrate` (spec §12).

A migration is a numbered SQL file in migrations/. The runner applies each file at most once,
in name order, and records it in schema_migrations. This is the core of what tools like
Alembic do, written out so every step is visible.

Rules it enforces:
- Each file and its bookkeeping row run in ONE transaction: a failing migration leaves
  nothing half-applied and is not recorded, so fixing it and rerunning is safe.
- Running twice in a row is a no-op the second time.
- On failure it exits non-zero, so a deploy that runs `migrate && uvicorn` stops before the
  new code starts against an old schema.
"""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

_CREATE_BOOKKEEPING = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


def migrate(
    database_url: str,
    migrations_dir: Path = MIGRATIONS_DIR,
    out: Callable[[str], object] = print,
) -> list[str]:
    """Apply every pending migration; return the names of the files applied."""
    # autocommit=True means "no implicit transaction". Each `with conn.transaction()` below is
    # then a real BEGIN…COMMIT of its own, so earlier files stay applied if a later one fails.
    # prepare_threshold=None: never use server-side prepared statements, which Neon's
    # transaction-pooling endpoint cannot keep across transactions (D30).
    with psycopg.connect(database_url, autocommit=True, prepare_threshold=None) as conn:
        conn.execute(_CREATE_BOOKKEEPING)
        applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}

        # sorted() on names gives numeric order because the numbers are zero-padded (0002 < 0010).
        done = []
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            with conn.transaction():
                # No parameters, so psycopg sends the whole file, several statements included.
                conn.execute(sql)
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.name,))
            out(f"applied {path.name}")
            done.append(path.name)

    if not done:
        out("nothing to apply")
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply pending SQL migrations.")
    parser.add_argument("--database-url", help="defaults to DATABASE_URL")
    parser.add_argument("--migrations-dir", type=Path, default=MIGRATIONS_DIR)
    args = parser.parse_args(argv)

    if args.database_url:
        url = args.database_url
    else:
        # Imported here so `--database-url` works without a valid app configuration.
        from app.config import settings

        url = settings.database_url

    try:
        migrate(url, args.migrations_dir)
    except Exception as exc:  # noqa: BLE001 — any failure must stop the deploy
        print(f"migration failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
