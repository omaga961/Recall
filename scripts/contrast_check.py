"""WCAG contrast check for the colour pairs Recall's CSS actually uses (spec §16: text
contrast of at least 4.5:1). Reads the custom properties from app/static/css/app.css, for both
the light theme and the dark theme, so a colour change can't quietly break contrast.

    python scripts/contrast_check.py      # exit code 1 if any pair fails
"""

import re
import sys
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "app.css"

# (foreground, background, minimum ratio, where it's used)
PAIRS = [
    ("--fg", "--bg", 4.5, "body text on the page"),
    ("--fg", "--surface", 4.5, "text on panels and cards"),
    ("--muted", "--bg", 4.5, "secondary text on the page"),
    ("--muted", "--surface", 4.5, "secondary text on panels"),
    ("--accent", "--bg", 4.5, "links on the page"),
    ("--accent", "--surface", 4.5, "links and the revealed answer on panels"),
    ("--on-accent", "--accent", 4.5, "primary button text"),
    ("--on-accent", "--accent-hover", 4.5, "primary button text (hover)"),
    ("--danger", "--surface", 4.5, "field errors on panels"),
    ("--danger", "--bg", 4.5, "field errors on the page"),
    ("--on-accent", "--danger", 4.5, "danger button text"),
    ("--fg", "--danger-soft", 4.5, "error alert text"),
    ("--fg", "--accent-soft", 4.5, "info alert and study bar text"),
    ("--muted", "--accent-soft", 4.5, "cards-left counter in the study bar"),
    ("--control-border", "--surface", 3.0, "input and button borders (non-text: 3:1)"),
    ("--control-border", "--bg", 3.0, "input and button borders on the page (non-text: 3:1)"),
    ("--focus", "--bg", 3.0, "focus outline (non-text: 3:1)"),
]


def variables(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})", block))


def themes(css: str) -> dict[str, dict[str, str]]:
    light = variables(re.search(r":root\s*{(.*?)}", css, re.S).group(1))
    dark_block = re.search(r"prefers-color-scheme:\s*dark\)\s*{\s*:root\s*{(.*?)}", css, re.S)
    dark = {**light, **variables(dark_block.group(1))}
    return {"light": light, "dark": dark}


def luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def ratio(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def main() -> int:
    failures = 0
    for theme, colours in themes(CSS.read_text(encoding="utf-8")).items():
        print(f"\n{theme} theme")
        for fg, bg, minimum, use in PAIRS:
            if fg not in colours or bg not in colours:
                print(f"  MISSING {fg} or {bg} ({use})")
                failures += 1
                continue
            value = ratio(colours[fg], colours[bg])
            ok = value >= minimum
            failures += not ok
            print(f"  {'ok  ' if ok else 'FAIL'} {value:5.2f}:1 (≥{minimum}) {fg} on {bg}: {use}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
