"""Tests for viz/merchant_leaderboard_card.py."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[2]
TMC_RUNS = REPO / "runs" / "tmc" / "variants"

from viz.merchant_leaderboard_card import (  # noqa: E402
    RULE_NAMES,
    aggregate_metrics,
    render_merchant_leaderboard_card,
)


def test_aggregate_metrics_means_are_per_rule():
    """Pure-logic test: the per-rule rollup is just a mean across variants."""
    df = pd.DataFrame([
        # hard_stop across 2 variants
        {"variant": "v1", "rule": "hard_stop", "days_run": 30, "ΔCR_pp": 1.0,
         "ΔPrepaid_pp": -0.2, "parity_match_rate": 0.5,
         "rule_truth_match_rate": 0.1, "decided_rate": 0.8},
        {"variant": "v2", "rule": "hard_stop", "days_run": 30, "ΔCR_pp": 3.0,
         "ΔPrepaid_pp": 0.2, "parity_match_rate": 0.7,
         "rule_truth_match_rate": 0.3, "decided_rate": 1.0},
        # long_tail_projection 1 variant
        {"variant": "v1", "rule": "long_tail_projection", "days_run": 10,
         "ΔCR_pp": -0.5, "ΔPrepaid_pp": 0.0, "parity_match_rate": 0.4,
         "rule_truth_match_rate": 0.05, "decided_rate": 1.0},
    ])
    rollup = aggregate_metrics(df)

    hs = rollup[rollup["rule"] == "hard_stop"].iloc[0]
    assert int(hs["n_variants_with_data"]) == 2
    assert hs["mean_days_run"] == 30.0
    assert hs["mean_ΔCR_pp"] == 2.0
    assert hs["mean_ΔPrepaid_pp"] == 0.0
    assert hs["mean_parity_match_rate"] == 0.6
    assert hs["mean_truth_match_rate"] == pytest.approx(0.2)
    assert hs["mean_decided_rate"] == pytest.approx(0.9)

    lt = rollup[rollup["rule"] == "long_tail_projection"].iloc[0]
    assert int(lt["n_variants_with_data"]) == 1
    assert lt["mean_days_run"] == 10.0
    assert lt["mean_ΔCR_pp"] == -0.5


def test_aggregate_metrics_empty():
    rollup = aggregate_metrics(pd.DataFrame())
    assert len(rollup) == 0
    assert "rule" in rollup.columns


@pytest.mark.skipif(not TMC_RUNS.exists(),
                    reason="runs/tmc/variants/ not present")
def test_render_tmc_card(tmp_path):
    out = tmp_path / "out"
    path = render_merchant_leaderboard_card("TMC", out_dir=out)
    assert path.exists()
    size = path.stat().st_size
    assert size > 10 * 1024, f"HTML too small ({size} bytes)"

    html = path.read_text()
    for rule in RULE_NAMES:
        assert rule in html, f"missing rule {rule!r} in HTML"
    assert "leaderboard" in html
    # At least 5 variant names appear in the heatmap or footer.
    variants = [p.name for p in TMC_RUNS.iterdir()
                if p.is_dir() and p.name != "_summary"]
    hits = sum(1 for v in variants if v in html)
    assert hits >= 5, f"only {hits} variants present in HTML"
