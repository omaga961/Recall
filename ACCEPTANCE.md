# Final acceptance checklist (spec §24)

Status on 2026-12-03. ✅ done and verified · ⏳ needs the owner.

## Product
| Item | Status | Evidence |
|---|---|---|
| A stranger can register, study and come back to due cards without help | ✅ | live smoke test (P14); the demo account; 459 tests |
| F1–F7 meet all their criteria | ✅ (F7's real-model eval ⏳) | feature tests; F7 validation tested with fakes; the eval needs an API key (EVALS.md) |
| F8–F9 done, or skipped with a reason | ✅ | `test_csv.py`, `test_settings.py` |
| Works on a phone | ✅ in a browser at 360 px; ⏳ real device | QUALITY.md (149 browser checks); the owner's phone checklist |
| The dictionary and AI fail gracefully when unavailable | ✅ | 503 paths tested; live generator shows "unavailable" without a key |

## Engineering
| Item | Status | Evidence |
|---|---|---|
| ≥ 45 meaningful tests, all passing | ✅ | **459** tests, 98% coverage, plus over 60 planted bugs caught |
| Ruff clean; CI green; merges blocked on red | ✅ | CI on every push/PR; red-✗ proof in DECISIONS D-CI-PROOF |
| The scheduler has no framework or DB imports | ✅ | `test_scheduler_imports_only_the_standard_library` |
| No SQL built from strings anywhere | ✅ | `tests/test_no_string_sql.py` scans every file |
| Migrations numbered; none edited after it ran | ✅ | `migrations/0001–0004`, unchanged since P3 |

## Security
| Item | Status | Evidence |
|---|---|---|
| All 12 rows of §15 proven | ✅ | ATTACK_DAY.md (production) |
| The two-user authorisation test passes in production | ✅ | 14 routes, all 404 (ATTACK_DAY.md row 3) |
| No secret anywhere in git history | ✅ | all 33 commits scanned on attack day; checked again before every commit since |

## Operations
| Item | Status | Evidence |
|---|---|---|
| Live over HTTPS; `/healthz` green | ✅ | https://recall-w3k7.onrender.com/healthz |
| A real error was triggered and found in the logs | ✅ | error `5b0f3543` on attack day (then fixed) |
| The restore drill was done and timed | ✅ | 59.9 s restore-to-login (RUNBOOK.md) |

## You (the owner)
| Item | Status |
|---|---|
| Can explain any 20 lines, chosen at random | ⏳ prepare with DEFENCE.md and the REVIEW_LOG "owner to-do" notes |
| Pass the defence (§25) | ⏳ |
| Actually used Recall to study something | ⏳ |

## Deliverables (§24 "What you hand in")
| Deliverable | Status |
|---|---|
| Live URL with a demo account in the README | ✅ |
| Public repo, one PR per feature, each with a self-review | ✅ PRs #1–#18 |
| README: problem, screenshots, live link, CI badge, setup, architecture diagram, test command, cost per AI generation, known limitations | ✅ (cost is an estimate until the eval runs) |
| DECISIONS.md (≥ 5 entries, including the spec's examples) | ✅ 30 entries |
| EVALS.md (before/after one prompt change) | ⏳ needs an API key (P12) |
| RUNBOOK.md with the restore time measured | ✅ |
| REVIEW_LOG.md, WORKFLOW.md, CLAUDE.md | ✅ |
| 5-minute demo video | ⏳ owner (suggested outline below) |

## Demo video outline (5 minutes)
1. **The problem** (30 s): forgetting curves; re-reading doesn't work; active recall + spacing.
2. **Live walkthrough** (2.5 min): register → create a deck → add a card with **Look up** → study with Space and 1–4 (show Again coming back) → the dashboard chart and streak → export CSV. Mention the 404s another user gets.
3. **Code you're proud of** (1 min): `scheduler.py` and its worked-example tests, or the review transaction (row lock + version check → exactly one review per press).
4. **One thing you'd do differently** (1 min): server-side sessions and scheduled backups from day one; or "run it in a real browser earlier": three UI bugs only showed up in P16.
