"""Tests for the V1 baseline simulation HTML card."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[2]
BASELINE_PARENT = REPO / "runs" / "tmc" / "base" / "baseline"

from viz.simulation_card import parity_long_to_wide, render_simulation_card  # noqa: E402


def _latest_baseline() -> Path | None:
    if not BASELINE_PARENT.exists():
        return None
    cands = sorted(p for p in BASELINE_PARENT.iterdir() if p.is_dir())
    return cands[-1] if cands else None


def test_parity_long_to_wide_selects_columns_and_skips_missing():
    """Pure-logic helper: keep only the parity columns we render; tolerate missing ones."""
    df = pd.DataFrame([
        {"S1": "L", "S2": "L", "S3": "L",
         "prod_state": "control_only", "sim_state": "control_only",
         "prod_converged": 7.0, "sim_converged": 8.0,
         "prod_winner": "control,control", "sim_winner": "control,control",
         "state_match": True, "winner_match": True,
         "noise_col": "ignored"},
        {"S1": "H", "S2": "H", "S3": "H",
         "prod_state": "in_progress", "sim_state": "in_progress",
         "prod_converged": None, "sim_converged": None,
         "prod_winner": "(none)", "sim_winner": "(none)",
         "state_match": True, "winner_match": True,
         "noise_col": "ignored"},
    ])
    wide = parity_long_to_wide(df)
    assert list(wide.columns) == [
        "S1", "S2", "S3", "prod_state", "sim_state",
        "prod_converged", "sim_converged",
        "prod_winner", "sim_winner",
        "state_match", "winner_match",
    ]
    # Idempotent: passing wide back in returns the same shape.
    assert parity_long_to_wide(wide).equals(wide)
    # Missing columns are silently skipped.
    minimal = pd.DataFrame([{"S1": "L", "S2": "L", "S3": "L", "state_match": True}])
    out = parity_long_to_wide(minimal)
    assert list(out.columns) == ["S1", "S2", "S3", "state_match"]


@pytest.mark.skipif(_latest_baseline() is None, reason="no TMC baseline runs present")
def test_render_simulation_card_against_real_run():
    """End-to-end smoke against the latest TMC baseline run."""
    run_dir = _latest_baseline()
    out_path = render_simulation_card(run_dir)
    assert out_path.exists()
    assert out_path == run_dir / "simulation_card.html"
    html = out_path.read_text(encoding="utf-8")
    assert len(html) > 5000, f"expected >5KB, got {len(html)}B"
    assert ("TMC" in html) or ("The Man Company" in html)
    for token in ("decision parity", "overall", "<table", "Plotly", "Per-cell CR delta"):
        assert token.lower() in html.lower(), f"missing token {token!r}"


def test_render_simulation_card_handles_missing_comparison(tmp_path: Path):
    """If `comparison_to_prod.csv` is absent, render a minimal valid HTML stub instead of crashing."""
    # Write a stub meta.json so the no-comparison path still has a name to print.
    (tmp_path / "meta.json").write_text('{"merchant": "Stub"}')
    out_path = render_simulation_card(tmp_path)
    assert out_path.exists()
    html = out_path.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert "no comparison data" in html.lower() or "no comparison" in html.lower()
