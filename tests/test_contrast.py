"""Spec §16: text contrast of at least 4.5:1, plus 3:1 for control borders and the focus ring.
Runs scripts/contrast_check.py against the real stylesheet, in both themes."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "contrast_check.py"
spec = importlib.util.spec_from_file_location("contrast_check", SCRIPT)
contrast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contrast)


def test_every_colour_pair_meets_wcag_aa_in_both_themes(capsys):
    assert contrast.main() == 0, capsys.readouterr().out


def test_the_ratio_formula():
    assert round(contrast.ratio("#000000", "#ffffff"), 2) == 21.0
    assert round(contrast.ratio("#777777", "#ffffff"), 2) == 4.48  # the classic "just fails" grey
