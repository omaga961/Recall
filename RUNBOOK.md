# Runbook

**Production:** https://recall-w3k7.onrender.com · Render service `srv-dc8ramm1egvs73dar33g` ("recall", Docker, free, Ohio) · Neon project `winter-breeze-90803204`, branch `production`, database `recall` (Postgres 18).
**Dashboards:** [Render service](https://dashboard.render.com/web/srv-dc8ramm1egvs73dar33g) · [Neon console](https://console.neon.tech/) · [GitHub Actions](https://github.com/omaga961/Recall/actions)

## "The site is down", in order

1. **Is it just asleep?** The free plan sleeps after 15 minutes without traffic. Open the site, wait 60 seconds, and reload.
2. **Open `/healthz`:** https://recall-w3k7.onrender.com/healthz
   - `200 {"status":"ok"}` → the app and the database are fine; the problem is elsewhere (a specific page: search the logs, below).
   - `503 {"status":"unavailable"}` → **the database** is unreachable: go to step 4.
   - A timeout or a Render error page → **the app** isn't running: go to step 3.
3. **Render → the service → Events / Logs.** Did the latest deploy fail?
   - The container runs `python -m app.migrate` before starting, so **a failed migration shows up here and fails the deploy** (Render keeps the previous version running).
   - Find a specific error by the id the user saw on the 500 page: search the logs for `rid=<id>` (`render logs -r srv-dc8ramm1egvs73dar33g --limit 500 -o text | grep <id>`).
4. **Neon console:** is the project suspended, over a limit, or the compute stuck? The app connects through the **pooled** endpoint (`…-pooler…`, `sslmode=require`).
5. **Roll back:** redeploy the last good commit. In Render: Deploys → the last good one → "Redeploy". From a terminal: `render deploys create srv-dc8ramm1egvs73dar33g --commit <good-sha> --wait`. Then fix forward with a normal PR. **Never edit a migration that has already run**; add a new numbered one.
6. **Write it down:** what happened, how it was noticed, what fixed it, and what will prevent it next time. Append it to the incident log at the bottom of this file.

## Backups

**Make one** (from Git Bash, with Docker Desktop running):
```bash
export DATABASE_URL="$(neon connection-string --project-id winter-breeze-90803204 --branch production \
  --database-name recall --role-name neondb_owner)"      # the DIRECT string, not --pooled
scripts/backup.sh                                        # → ~/recall-backups/recall-<UTC timestamp>.dump
unset DATABASE_URL
```
- `pg_dump` runs from the `postgres:18` image, so its version always matches the server. An older `pg_dump` refuses to dump a newer server; that's the trap the spec warns about.
- Use the **direct** connection string: `pg_dump` needs a real session, which Neon's transaction-pooling endpoint doesn't provide.
- Backups contain user data: they are written **outside the repo** (the script refuses otherwise) and `*.dump` is git-ignored.
- **When:** before every deploy that adds a migration, and at least weekly. Backups are currently manual (see "What we would lose" below).

## Restore

**Into a new, empty database. Never over the live one** (`restore.sh` refuses a database that already has tables):
```bash
neon databases create --project-id winter-breeze-90803204 --branch production \
  --name recall_restored --owner-name neondb_owner
export TARGET_DATABASE_URL="$(neon connection-string --project-id winter-breeze-90803204 --branch production \
  --database-name recall_restored --role-name neondb_owner)"
scripts/restore.sh ~/recall-backups/recall-<timestamp>.dump   # prints row counts when done
unset TARGET_DATABASE_URL
```
**To make the restored copy live:**
1. Check it: run the app locally against it and log in.
2. Point Render's `DATABASE_URL` at it, using the **pooled** connection string of `recall_restored`.
3. Render redeploys with the new environment variable.
4. Keep the old database until you're sure.

## Restore drill: done and timed

**2026-12-03, production → a second Neon database (`recall_restore_drill`, deleted afterwards):**

| Step | Time |
|---|---|
| Back up production (`scripts/backup.sh`, 24 KB, 8 tables with data) | 35.3 s |
| Create the second database + `scripts/restore.sh` | 30.5 s |
| Start a local copy of the app on it and log in as `demo@recall.test` | 29.4 s |
| **From "need to restore" to "logged in on the restored copy"** (excluding the backup) | **59.9 s** |
| **The whole drill, backup included** | **95.2 s** |

**Result:** the restored copy matched production exactly (1 user, 2 decks, 25 cards, 81 reviews, migrations 0001–0004). The demo user could log in, and the dashboard showed the same numbers as production (2 due, 7 new, a 9-day streak, 30 reviews in 7 days, 73% retention).

Rehearsed first on the local database, which also proved the guards: a second restore into the same (now non-empty) database was refused; a backup directory inside the repo was refused; a failing dump leaves no partial file.

## What we would lose if the database died right now

Everything written since the **last backup**, because backups are manual. At the time of the drill, that meant nothing (the backup was minutes old); after a week without one, it would be a week of reviews. Neon also keeps its own history for point-in-time restore. How far back depends on the current plan, so check the Neon console before relying on it. A scheduled backup (a cron job running `backup.sh` somewhere with a key) is the obvious next step and is recorded in `IDEAS.md`.

## Other operations

- **Rotate `SECRET_KEY`:** set a new value in Render (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Every session cookie becomes invalid, so **everyone is logged out**; no data is affected.
- **Enable the AI generator:** create a key at https://openrouter.ai/keys and set it as `LLM_API_KEY` in Render's environment (`LLM_MODEL` defaults to `openrouter/free`). If generations start failing with "unavailable" late in the day, the free tier's daily limit has been reached; it resets the next day. Without it, the generator answers "unavailable" and the rest of the app is unaffected.
- **Re-check security:** `python scripts/attack_day.py https://recall-w3k7.onrender.com` (two throwaway accounts that delete themselves).
- **Deploys:** every merge to `main` deploys by itself (Render ↔ GitHub, connected 2026-12-03); only CI-green code can reach `main`.

## Incident log
- **2026-12-03 · A NUL byte in any input caused a 500.** Found on attack day (error `5b0f3543`, a `psycopg.DataError` in the logs). Fixed with an app-wide input guard (PR #15). Prevention: a test file for it; `attack_day.py` checks it.
- **2026-12-03 · Merges didn't deploy.** The Render service had been created from the repo's public URL, without Render's GitHub App, so it never heard about new commits. Prevention: GitHub connected to Render; auto-deploy confirmed on PR #17.
