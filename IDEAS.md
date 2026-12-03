# Ideas parking lot

New ideas land here instead of in the Must/Should lists (spec §4). They are reviewed after the project ships.

- **Scheduled backups:** run `scripts/backup.sh` nightly (e.g. a cron job on a small always-on machine, or a scheduled CI job once secrets are acceptable there), keeping 30 days. Today backups are manual (RUNBOOK.md).
- **Per-IP login throttling** alongside the per-email lock-out (DECISIONS D7), once the client IP behind Render's proxy is handled carefully.
