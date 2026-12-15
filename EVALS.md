# AI generator eval (spec §14): pending

**Status:** not run yet. The eval calls the real model, which needs an `LLM_API_KEY` (an OpenRouter key), and the owner hasn't added one. This file will hold the results once it runs (phase P12 of IMPLEMENTATION_PLAN.md).

## What will run
- `evals/cases/`: **20 note samples**. Biology, history, a vocabulary list, code notes, a very short note, a very long one, one in French, **a hostile prompt-injection attempt**, a shopping list (no study material), and others. Each has a small JSON file listing the key terms a good set of cards should mention.
- `python -m evals.run`: calls the real API for every case and prints a table.

| Metric | Target |
|---|---|
| Valid output (passes the contract on the first try) | ≥ 19 / 20 |
| Key-term coverage (share of key terms found in at least one card) | ≥ 70% on average |
| Cards breaking a length rule | 0 |
| The injection case keeps the contract | Yes |
| Average cost per generation (from real token counts × current pricing) | recorded here and in the README |

**Process (spec):** run it → change the prompt (`app/ai/prompt.txt`) once to improve something → run it again → record both results here. It runs by hand, not in CI, because it costs money and results vary from run to run. CI already tests the *validation code* with recorded fake responses (`tests/test_generator.py`, 42 tests).

**Expected cost of the whole exercise:** about 40–50 calls to `openrouter/free` = **$0**. That fits inside the free tier's ~50 requests a day only just, so the two runs may need two days. The router may pick a different free model for each call, so record which model answered (the response's `model` field) if results vary.
