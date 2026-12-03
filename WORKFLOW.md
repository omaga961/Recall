# Workflow: delegate or write? (spec §22)

How AI was used on this project, and the rules to keep, updated at the end of the project with what was learned.

## How this project was actually built
- **The owner overrode §22** (DECISIONS D1): Claude wrote everything, including the scheduler, the clock logic and the migration runner, which the spec reserves for hand-writing. The owner's role was product owner and reviewer: deciding scope and ambiguities, approving every merge, connecting the accounts, doing the real-device checks.
- **Every phase followed the same loop:** a branch per phase → tests first for the pure logic (scheduler, clock, CSV parser) → the implementation → **planted bugs** to check the tests actually catch things → a PR with a written self-review → CI green → the owner says "merge".
- **What that means for the defence:** a human must still be able to explain any 20 lines. Hence "why" comments on the non-obvious lines in `scheduler.py`, `clock.py`, `migrate.py` and `security.py`, the REVIEW_LOG "owner to-do before the defence" notes, and DEFENCE.md.

## Rules that proved their worth
1. **Plant the bug before trusting the test.** Coverage said 100%, but planting real bugs (a 1.03 ease floor, a dropped `user_id` filter, `<` instead of `<=`) exposed tests that couldn't see them: the missing row-lock test, the repo-level authorisation tests, the timeout assertion. Roughly one in six planted bugs survived the first try, and each survivor led to a better test.
2. **"Green" is not "works": run it for real.** Three classes of bug were invisible to the 459-test suite and only appeared when something real ran:
   - **NUL bytes → 500:** found by attacking production on attack day.
   - **Space double-grading** and **lost autofocus:** found by driving the UI in a real browser.
   - **`hidden` elements still displayed:** found only by *looking at a screenshot*, since every DOM check said "hidden".
3. **Rehearse anything risky locally first.** The backup script's "never write inside the repo" guard was broken (Windows `C:/` vs `/c/` paths); the local rehearsal caught it before production was touched.
4. **Make the recurring mistake impossible, not just "remembered".** An f-string table name in a test SQL query was caught by hand three times (P6, P7, P13); the fourth fix was `tests/test_no_string_sql.py`, which scans the whole codebase.
5. **Never trust a tool's success message without checking the effect.**
   - A mutation script reported results for bugs that were never planted (Git Bash rewrote backslashes); it now refuses to report unless the replacement matched exactly once.
   - "Auto-deploy: on" was displayed while nothing deployed; the deploy list showed the truth.
6. **Ask before outward-facing or hard-to-undo actions.** Merging, creating the public Render service, and anything touching production waited for the owner's explicit go-ahead. Twice the permission system blocked an action taken without it (an over-broad process kill; a merge before approval), and both blocks were right.
7. **Secrets never pass through the conversation.** Connection strings and keys were generated and passed inside commands, never printed; `.env` is never committed. An API key stays out of chat.

## Delegate or write: the rules going forward
| Work | Rule |
|---|---|
| Pure algorithms (scheduler, date logic) | Tests first, by a human or reviewed line by line; plant bugs; no merge until every line can be explained |
| Security (auth, CSRF, authorisation, input guards) | AI may draft; a human checks it against the threat table (§15) and attacks the running app |
| SQL | AI may suggest; run `EXPLAIN` on anything on a hot path; count queries per page with a test |
| Templates, CSS, small JS | Fine to delegate, **but** verify in a real browser, with screenshots looked at by a person |
| The AI prompt | The owner iterates it, measured by the eval (P12) |
| Anything outward-facing (deploys, merges, accounts, production data) | Explicit human approval, every time |

**The three-prompt rule** (§22) held up: when something failed three times (the Render CLI flags, a headless-browser timeout), stopping to read the actual output beat retrying.
