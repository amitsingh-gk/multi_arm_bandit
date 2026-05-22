"""Tests for the (variant x rule) HTML eval card."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[2]
RULE_RUN_DIR = REPO / "runs" / "tmc" / "variants" / "baseline_projected" / "hard_stop" / "2026-05-08T06-16-35Z"
BASELINE_RUN_DIR = REPO / "runs" / "tmc" / "variants" / "baseline_projected" / "2026-05-08T06-07-56Z"

from viz.rule_eval_card import parity_to_heatmap_values, render_rule_eval_card  # noqa: E402


def test_parity_to_heatmap_values_classifications():
    """Pure-logic check that rule_vs_baseline values map correctly to heatmap floats."""
    df = pd.DataFrame([
        {"S1": "L", "S2": "L", "S3": "L",
         "rule_winner": "1,1", "baseline_winner": "1,1",
         "rule_vs_baseline": "match"},
        {"S1": "H", "S2": "H", "S3": "H",
         "rule_winner": "0,1", "baseline_winner": "1,0",
         "rule_vs_baseline": "differ"},
        {"S1": "M", "S2": "M", "S3": "M",
         "rule_winner": "control,control", "baseline_winner": "(none)",
         "rule_vs_baseline": "rule_decided_baseline_did_not"},
        {"S1": "L", "S2": "M", "S3": "H",
         "rule_winner": "(none)", "baseline_winner": "(none)",
         "rule_vs_baseline": "baseline_decided_rule_did_not"},
    ])
    values, labels = parity_to_heatmap_values(df)
    assert values[("L", "L", "L")] == 1.0
    assert values[("H", "H", "H")] == 0.0
    assert values[("M", "M", "M")] == 0.5
    assert values[("L", "M", "H")] == 0.5
    # Labels should contain both winner strings.
    assert "1,1" in labels[("L", "L", "L")]
    assert "control,control" in labels[("M", "M", "M")]


@pytest.mark.skipif(
    not (RULE_RUN_DIR.exists() and BASELINE_RUN_DIR.exists()),
    reason="example variant x rule run dirs not present in this checkout",
)
def test_render_rule_eval_card_against_real_run(tmp_path):
    """End-to-end smoke: render against the committed example run, check HTML shape."""
    out_path = render_rule_eval_card(RULE_RUN_DIR, BASELINE_RUN_DIR)
    assert out_path.exists()
    assert out_path == RULE_RUN_DIR / "rule_eval_card.html"

    html = out_path.read_text(encoding="utf-8")
    assert len(html) > 5000, f"expected >5KB, got {len(html)}B"
    for token in ("Rule eval", "hard_stop", "baseline_projected", "<table", "Plotly"):
        assert token in html, f"missing token {token!r} in generated HTML"


@pytest.mark.skipif(
    not RULE_RUN_DIR.exists(),
    reason="example rule run dir not present",
)
def test_render_rule_eval_card_autodiscovers_baseline():
    """When baseline_run_dir is omitted, the variant root's latest timestamp dir is used."""
    out_path = render_rule_eval_card(RULE_RUN_DIR, baseline_run_dir=None)
    assert out_path.exists()
    assert out_path.stat().st_size > 5000
