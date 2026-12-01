# Review log

Every AI-written change or AI review: what was kept or rejected, and why (spec §22).

## P1 · SM-2 scheduler (`app/scheduler.py`, `tests/test_scheduler.py`)
- **Author:** Claude (spec §22 overridden; see DECISIONS.md D1).
- **Process:** tests committed first and seen failing (`ImportError`), then the implementation, which passed all 47 scheduler tests on the first run.
- **Verification beyond green tests:** three planted bugs from the §25 list were each caught by the suite: ease floor 1.03 (2 failures), interval multiplied by the old ease (2 failures), banker's rounding instead of half-up (2 failures). Line coverage of `scheduler.py` is 100%.
- **Kept:** Decimal arithmetic internally, with floats only at the `CardState` boundary; `preview()` implemented by calling `schedule()`; strict lower-case `Grade.from_name`.
- **Owner to-do before the defence:** reproduce worked-example row 3 by hand (6 × 2.60 = 15.6 → 16) and row 7 (6 × 2.14 = 12.84 → 13), and explain why `round(2.5) == 2`.
