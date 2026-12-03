#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into an EMPTY database (spec §21).
#
#   TARGET_DATABASE_URL='postgresql://…' scripts/restore.sh ~/recall-backups/recall-….dump
#
# It refuses to run if the target already has tables: a restore must never be merged into,
# or overwrite, a database that is in use. For a full recovery, create a new empty database,
# restore into it, check it, then point the app's DATABASE_URL at it.
set -euo pipefail

dump="${1:?Usage: TARGET_DATABASE_URL=… scripts/restore.sh <file.dump>}"
: "${TARGET_DATABASE_URL:?Set TARGET_DATABASE_URL to the EMPTY database to restore into}"
PG_IMAGE="${PG_IMAGE:-postgres:18}"
[[ -f "$dump" ]] || { echo "No such file: $dump" >&2; exit 1; }

psql_target() {
  docker run --rm -i -e TARGET_DATABASE_URL "$PG_IMAGE" \
    sh -c 'psql "$TARGET_DATABASE_URL" -v ON_ERROR_STOP=1 -tA "$@"' psql "$@"
}

tables="$(psql_target -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
if [[ "$tables" != "0" ]]; then
  echo "Refusing to restore: the target database already has $tables tables in public." >&2
  exit 1
fi

# --exit-on-error: stop at the first problem instead of leaving a half-restored database.
docker run --rm -i -e TARGET_DATABASE_URL "$PG_IMAGE" \
  sh -c 'pg_restore --no-owner --no-privileges --exit-on-error --dbname="$TARGET_DATABASE_URL"' < "$dump"

echo "Restored $dump. Row counts:"
psql_target -c "
  SELECT 'users ' || (SELECT count(*) FROM users)
      || ' · decks ' || (SELECT count(*) FROM decks)
      || ' · cards ' || (SELECT count(*) FROM cards)
      || ' · reviews ' || (SELECT count(*) FROM reviews)
      || ' · migrations ' || (SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations)"
