# Quality pass (spec §16)

Checked on 2026-12-03 against a local server with the demo data, in a real browser (Chromium via Playwright) at 360, 768 and 1440 px, with axe-core 4.14.1 for WCAG 2.1 A/AA. Rerunnable:

```
pip install -r requirements-ui.txt && python -m playwright install chromium
python scripts/ui_check.py http://127.0.0.1:8000 demo@recall.test <password> <axe.min.js> <out-dir>
python scripts/contrast_check.py        # also runs in CI as tests/test_contrast.py
```

**Result: 149 browser checks pass on two consecutive runs (0 failures).** The contrast check passes in both themes. Six real problems were found and fixed along the way (below).

## Checklist

| §16 item | Status | Evidence |
|---|---|---|
| Every input has a `<label>`; errors linked with `aria-describedby` | ✅ | form macros (`_macros.html`); axe `label` rules clean on every page |
| Study session works with the keyboard alone; focus always visible | ✅ | `ui_check.py`: a full session with Space and 1–4 only; focus outline `solid` |
| Text contrast ≥ 4.5:1 | ✅ | `scripts/contrast_check.py`: 32 colour pairs, light and dark; in CI |
| Answer region announces itself (`aria-live="polite"`) | ✅ | checked in the browser; the region is always present and filled on reveal |
| Semantic tags (`header`, `main`, `nav`, `button`) | ✅ | templates; axe landmark rules clean |
| `<html lang="en">` and a meaningful `<title>` | ✅ | `base.html`; per-page titles; axe `html-has-lang` / `document-title` clean |
| 360–1440 px with no horizontal scrolling | ✅ | `scrollWidth − clientWidth ≤ 0` on 12 pages × 3 widths |
| Grade buttons fit on a phone (2×2 is fine) | ✅ | 2×2 below 30rem, one row above; all inside the viewport at 360 px |
| Tested on a real phone | ⏳ **owner** | needs a physical device; see the checklist below |
| Pages respond in < 300 ms locally after warm-up | ✅ | slowest median 21.6 ms (search on the deck page); 13 pages measured, 15 runs each |
| ≤ 5 SQL queries per page | ✅ | `CountingConnection` tests: deck list 2, deck page 4, queue 4, dashboard 5 |
| CSS + JS < 100 KB (excluding a chart library; we have none) | ✅ | 32.4 KB in total |
| Custom 404 and 500 pages with a link home | ✅ | `404.html`, `error.html`; axe clean; the 500 page shows the request id |
| Form errors next to the field, input kept | ✅ | every form test asserts both; passwords never echoed |
| One log line per request (method, path, status, duration, user id), no secrets | ✅ | `RequestContextMiddleware`; query strings never logged; `test_shell.py` |
| Unhandled exceptions logged with a traceback and request id, shown on the 500 page | ✅ | **done in production** on attack day: error `5b0f3543` found in the Render logs (`ATTACK_DAY.md`, row 9) |
| COULD: error-tracking service | ➖ | not added (scope); the request-id logs cover the need for now |

## Problems found and fixed in this pass

1. **A second Space silently graded the card "Good".** After the reveal, focus is on the Good button, and the browser's default "Space clicks the focused button" graded the card on a double-tap. Fix: while a card is on screen, Space only ever means "show answer" (`study.js`). Guarded by `ui_check.py`.
2. **The "add another" flow didn't focus the front field.** Chrome ignores `autofocus` and drops script-set focus when the URL has a `#fragment`, and the redirect went to `…?added=1#add-card`. Fix: redirect without the fragment (focusing the field scrolls it into view anyway), plus a JS safety net in `forms.js`.
3. **Elements marked `hidden` were still displayed.** `.study-card { display: flex }` and `.grade-buttons { display: grid }` override the `hidden` attribute: an empty card frame under "All done for today", and grade buttons before the answer was revealed. **Only the screenshot showed it**, because every DOM check said "hidden". Fix: `[hidden] { display: none !important; }`. `ui_check.py` now also fails on any `[hidden]` element that's still displayed.
4. **Form-control borders were 1.48:1** (WCAG 1.4.11 needs 3:1 for a control's boundary). Fix: a separate `--control-border` (4.76:1 light, 5.61:1 dark); decorative panel borders keep the light grey.
5. **The light-mode focus ring was 2.05:1** (amber on near-white). Fix: `#b45309` (4.80:1); dark mode keeps the bright amber (8.77:1).
6. **Small buttons were 36 px tall on phones** (the spec says ≥ 44 px). Fix: `.btn-small` keeps 44 px below 40rem and shrinks only on wide screens.

Also fixed: **the Study buttons' accessible name didn't contain their visible text** (WCAG 2.5.3, "Label in Name"). Voice-control users saying "click Study 2" couldn't reach them. The name now starts with the visible text.

## Owner checklist: real phone (spec §16)
Open https://recall-w3k7.onrender.com on your phone (Android or iPhone), log in as the demo account (README), and check:
- [ ] Every page fits the screen width with no sideways scrolling, including the dashboard chart.
- [ ] The study screen: "Show answer", then the four grade buttons fit (2×2) and are easy to tap.
- [ ] The add-card form: after "Add card", the keyboard opens on the front field.
- [ ] Look up a word; generate (shows "unavailable" until an API key is set); import and export CSV.
- [ ] Rotate to landscape on the study screen.
