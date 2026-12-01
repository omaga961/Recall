# Decisions

Each entry records the options considered and why one was chosen. Numbering follows IMPLEMENTATION_PLAN.md §2; the remaining entries are written as each phase lands.

## D1 · Who writes the scheduler, the clock and the migration runner
- **Context:** spec §22 sets AI level 0–2 for the SM-2 scheduler, the clock/streak logic and the migration runner, so the student writes them by hand.
- **Options:** (a) follow §22 and hand-write all three; (b) let Claude write them as well.
- **Decision:** (b), made by the project owner on 2026-12-01.
- **Consequences:** a human still has to explain any 20 lines in the defence (§25). To make that possible: why-comments on non-obvious lines, a test-first workflow for the scheduler, clock and CSV parser, a defence crib sheet in phase P18, and a full reread in week 4.

## D2 · AI generation quota counts every attempt
- **Decision:** every row in `ai_generations` counts toward the daily quota, whether its status is `ok`, `invalid_output` or `error`. A slot is reserved before the LLM call. Notes that fail validation, and a missing API key, are rejected before reserving a slot.
- **Why:** it caps spend even when the provider or the prompt misbehaves, and the check-and-reserve is a single short transaction.

## D3 · The new-card limit is per user, across all decks
- **Decision:** N = `new_cards_per_day` − (reviews today where `was_new`), counted across all of the user's decks.
- **Why:** this matches the spec wording and the `users.new_cards_per_day` column. Per-deck limits would need a schema change.

## D28 · PostgreSQL 18 everywhere
- **Context:** the plan assumed 17. The Neon project `winter-breeze-90803204` was created on PG 18 (verified: `18.7`).
- **Decision:** use `postgres:18` for Compose, the CI service container, and `pg_dump`/`pg_restore` (run through Docker, so client version = server version).
- **Note:** PG 18 images store data under `/var/lib/postgresql/18/`, so `compose.yaml` mounts the volume at `/var/lib/postgresql`.

## D29 · Python 3.14 everywhere
- **Decision:** Python 3.14 for the venv, CI and the Docker image. Every pinned dependency installed cleanly from wheels on 3.14 (checked in P0).
