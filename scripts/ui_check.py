"""Real-browser quality pass (spec §16), using Playwright + Chromium and axe-core.

    pip install -r requirements-ui.txt && python -m playwright install chromium
    python scripts/ui_check.py <base-url> <email> <password> <axe.min.js> <out-dir>
    e.g. python scripts/ui_check.py http://127.0.0.1:8000 demo@recall.test pw axe.min.js shots

For every page at 360, 768 and 1440 px wide it checks: no horizontal scrolling, no console
errors (which would include any CSP violation), no axe-core WCAG 2.1 A/AA violations, and, at
360 px, that every button and form control is at least 44 px tall. It takes a screenshot of
each page at 360 px. Then it drives the JavaScript features the way a person would: a full
study session using only the keyboard, the dashboard chart, and the dictionary look-up.

Not part of CI: it needs a browser and a running app with demo data.
"""

import json
import re
import secrets
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

VIEWPORTS = {"phone-360": (360, 740), "tablet-768": (768, 1024), "desktop-1440": (1440, 900)}
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
problems: list[str] = []


def note(ok: bool, message: str) -> None:
    print(("  ok    " if ok else "  FAIL  ") + message)
    if not ok:
        problems.append(message)


def log_in(page: Page, base: str, email: str, password: str) -> None:
    page.goto(f"{base}/login")
    page.fill("#f-email", email)
    page.fill("#f-password", password)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base}/dashboard")


def audit_page(page: Page, name: str, axe: str, out: Path, viewport: str) -> None:
    page.wait_for_load_state("networkidle")
    overflow = page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    note(overflow <= 0, f"{viewport} {name}: no horizontal scroll ({overflow}px extra)")

    shown_hidden = page.evaluate(
        "[...document.querySelectorAll('[hidden]')]"
        ".filter(e => getComputedStyle(e).display !== 'none').map(e => e.id || e.className)"
    )
    note(not shown_hidden, f"{viewport} {name}: hidden elements really hidden {shown_hidden or ''}")

    page.add_script_tag(path=axe)
    result = page.evaluate(
        "tags => axe.run(document, {runOnly: {type: 'tag', values: tags}})", AXE_TAGS
    )
    violations = [
        f"{v['id']} ({v['impact']}, {len(v['nodes'])}×: {v['nodes'][0]['target']})"
        for v in result["violations"]
    ]
    note(
        not violations,
        f"{viewport} {name}: axe WCAG 2.1 AA "
        + ("clean" if not violations else "; ".join(violations)),
    )

    if viewport == "phone-360":
        small = page.evaluate(
            """() => [...document.querySelectorAll(
                   'button, .btn, input:not([type=hidden]):not([type=checkbox]),'
                   + ' select, textarea, nav a')]
                 .filter(e => e.offsetParent !== null)
                 .map(e => [e.getBoundingClientRect().height, e.outerHTML.slice(0, 60)])
                 .filter(([h]) => h < 43.5)"""
        )
        note(
            not small,
            f"{viewport} {name}: tap targets ≥ 44 px" + (f" — {small[:3]}" if small else ""),
        )
        page.screenshot(path=str(out / f"{name}.png"), full_page=True)


def study_session(page: Page, base: str, viewport: str) -> None:
    """Create a small deck through the real forms, study it with the keyboard only, delete it."""
    page.goto(f"{base}/decks")
    page.fill("#f-name", f"UI check {viewport} {secrets.token_hex(3)}")  # unique per run
    page.click("#new-deck button[type=submit]")
    page.wait_for_url("**/decks/*")
    deck = page.url.rsplit("/", 1)[1]
    for front, back in [("2 + 2?", "4"), ("Capital of Peru?", "Lima"), ("H2O is?", "Water")]:
        page.fill("#f-front", front)
        page.fill("#f-back", back)
        with page.expect_navigation():
            page.click("#add-card form button[type=submit]")
        page.wait_for_load_state("load")
    focused = page.evaluate("document.activeElement.id")
    note(
        focused == "f-front",
        f"{viewport} add another: front field focused after adding ({focused})",
    )

    navigations: list[str] = []
    page.on("framenavigated", lambda f: navigations.append(f.url) if f == page.main_frame else None)
    page.goto(f"{base}/decks/{deck}/study")
    page.wait_for_function("!document.querySelector('#study-card').hidden")
    start_navs = len(navigations)
    note(
        page.get_attribute("#study-back", "aria-live") == "polite",
        f"{viewport} study: answer region is aria-live=polite",
    )

    first_front = page.inner_text("#study-front")
    reviewed, again_came_back = 0, False
    while not page.is_visible("#study-summary") and reviewed < 20:
        front = page.inner_text("#study-front")
        page.keyboard.press("Space")
        page.wait_for_function("!document.querySelector('#grade-buttons').hidden")
        if reviewed == 0:
            focused = page.evaluate("document.activeElement.dataset.grade")
            outline = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
            note(
                focused == "good" and outline != "none",
                f"{viewport} study: Good is focused after reveal, focus visible ({outline})",
            )
            note(
                page.inner_text("#study-back") != "", f"{viewport} study: Space reveals the answer"
            )
            labels = page.eval_on_selector_all(".grade", "bs => bs.map(b => b.textContent)")
            note(
                all(re.fullmatch(r"\w+ · \d+d", label) for label in labels),
                f"{viewport} study: grade labels {labels}",
            )
            right = max(
                page.eval_on_selector_all(
                    ".grade", "bs => bs.map(b => b.getBoundingClientRect().right)"
                )
            )
            note(
                right <= page.viewport_size["width"],
                f"{viewport} study: grade buttons fit on screen",
            )
            # The P16 bug: a second Space must NOT grade the card through the focused button.
            page.keyboard.press("Space")
            page.wait_for_timeout(400)
            note(
                page.inner_text("#study-front") == front and page.is_visible("#grade-buttons"),
                f"{viewport} study: a second Space does not grade the card",
            )
        page.keyboard.press("1" if reviewed == 0 else "3")  # Again first, then Good
        page.wait_for_function(
            "document.querySelector('#grade-buttons').hidden"
            " || !document.querySelector('#study-summary').hidden",
            timeout=15000,
        )
        reviewed += 1
        if reviewed > 1 and front == first_front:
            again_came_back = True

    note(page.is_visible("#study-summary"), f"{viewport} study: summary after {reviewed} grades")
    note(again_came_back, f"{viewport} study: the card graded Again came back in the same session")
    note(len(navigations) == start_navs, f"{viewport} study: no page reload during the session")
    print("        summary: " + page.inner_text("#summary-text"))

    page.goto(f"{base}/decks/{deck}")
    page.click(".danger-zone summary")
    page.check("#f-confirm")
    page.click(".danger-zone button[type=submit]")
    page.wait_for_url(f"{base}/decks")


def main(base: str, email: str, password: str, axe: str, out_dir: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chromium")  # the full Chromium build, headless
        for viewport, (width, height) in VIEWPORTS.items():
            print(f"\n== {viewport} ==")
            # bypass_csp only lets the axe script be injected; the app's own CSP still applies
            # to everything else on the page, and console errors would reveal violations.
            context = browser.new_context(
                viewport={"width": width, "height": height}, bypass_csp=True
            )
            page = context.new_page()
            errors: list[str] = []
            page.on(
                "console", lambda m, errs=errors: errs.append(m.text) if m.type == "error" else None
            )
            page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))

            for name, path in [
                ("landing", "/"),
                ("login", "/login"),
                ("register", "/register"),
                ("not-found", "/nope"),
            ]:
                page.goto(base + path)
                audit_page(page, name, axe, out, viewport)
            # The 404 page was requested on purpose; Chrome logs it as a failed load.
            errors.clear()

            log_in(page, base, email, password)
            deck = re.search(r'href="/decks/(\d+)"', page.content()).group(1)
            page.goto(f"{base}/decks/{deck}")
            card = re.search(r'href="/cards/(\d+)/edit"', page.content()).group(1)
            for name, path in [
                ("dashboard", "/dashboard"), ("decks", "/decks"), ("deck", f"/decks/{deck}"),
                ("card-edit", f"/cards/{card}/edit"), ("generate", f"/decks/{deck}/generate"),
                ("import", f"/decks/{deck}/import"), ("settings", "/settings"),
                ("study", f"/decks/{deck}/study"),
            ]:  # fmt: skip
                page.goto(base + path)
                audit_page(page, name, axe, out, viewport)

            page.goto(f"{base}/dashboard")
            page.wait_for_selector("#daily-chart svg")
            bars = page.locator("#daily-chart rect.chart-bar").count()
            note(
                bars == 30,
                f"{viewport} dashboard chart: {bars} bars (30 expected, zero days included)",
            )

            page.goto(f"{base}/decks/{deck}")
            page.fill("#f-front", "ephemeral")
            page.click("[data-lookup-button]")
            page.wait_for_function(
                "document.querySelector('[data-lookup-status]')"
                ".textContent.includes('Definition from')",
                timeout=15000,
            )
            note(
                page.input_value("#f-back").startswith("("),
                f"{viewport} look-up filled the back: {page.input_value('#f-back')[:50]}…",
            )

            if viewport in ("phone-360", "desktop-1440"):
                study_session(page, base, viewport)

            note(
                not errors,
                f"{viewport}: no console errors" + (f" — {errors[:3]}" if errors else ""),
            )
            context.close()
        browser.close()

    print(f"\nscreenshots: {out}")
    print(f"{len(problems)} problem(s)" + (":\n- " + "\n- ".join(problems) if problems else ""))
    (out / "problems.json").write_text(json.dumps(problems, indent=2), encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
