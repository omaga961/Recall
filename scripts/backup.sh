#!/usr/bin/env bash
# Back up the Recall database to a timestamped file OUTSIDE the repository (spec §21).
#
#   DATABASE_URL='postgresql://…' scripts/backup.sh
#
# - pg_dump runs from the official postgres:18 image, so its version always matches the
#   server's (an older pg_dump refuses to dump a newer server).
# - The connection string is passed as an environment variable, never on the command line,
#   so it doesn't show up in process listings or shell history.
# - For Neon, use the DIRECT connection string (not the "-pooler" one): pg_dump needs a real
#   session, which a transaction-pooling endpoint doesn't give it.
# - Dumps contain user data: they must never be committed. The script refuses to write
#   inside the repository, and *.dump is in .gitignore as a second guard.
set -euo pipefail

: "${DATABASE_URL:?Set DATABASE_URL to the database to back up}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/recall-backups}"
PG_IMAGE="${PG_IMAGE:-postgres:18}"

repo_root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
# Normalise both paths with `cd … && pwd`: on Windows, git prints C:/… while the shell uses /c/….
[[ -n "$repo_root" ]] && repo_root="$(cd "$repo_root" && pwd)"
mkdir -p "$BACKUP_DIR"
backup_dir_abs="$(cd "$BACKUP_DIR" && pwd)"
if [[ -n "$repo_root" && "$backup_dir_abs/" == "$repo_root/"* ]]; then
  rmdir "$BACKUP_DIR" 2>/dev/null || true  # don't leave behind the empty folder we just made
  echo "Refusing to write a backup inside the repository ($backup_dir_abs)." >&2
  exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="$backup_dir_abs/recall-$stamp.dump"

# If anything below fails, delete the partial file rather than leave half a backup around.
trap 'rm -f "$out.partial"' ERR

# Custom format (-Fc): compressed, and pg_restore can restore it selectively.
# Write to a .partial file first, so a failed dump never looks like a complete backup.
docker run --rm -e DATABASE_URL "$PG_IMAGE" \
  sh -c 'pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL"' > "$out.partial"

# Prove the file is a readable archive before calling it a backup.
entries="$(docker run --rm -i "$PG_IMAGE" pg_restore --list < "$out.partial" | grep -c ' TABLE DATA ' || true)"
if [[ "$entries" -lt 1 ]]; then
  echo "Backup looks empty or unreadable; keeping it as $out.partial for inspection." >&2
  exit 1
fi
mv "$out.partial" "$out"
echo "Backup written: $out ($(du -h "$out" | cut -f1), $entries tables with data)"
