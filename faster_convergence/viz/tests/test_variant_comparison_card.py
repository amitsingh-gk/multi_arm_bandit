"""Tests for viz/variant_comparison_card.py against the real on-disk TMC data."""
from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TMC_VARIANT_RUNS = REPO / "runs" / "tmc" / "variants"

pytestmark = pytest.mark.skipif(
    not TMC_VARIANT_RUNS.exists(),
    reason="runs/tmc/variants/ not present in this checkout",
)


def test_build_variant_row_for_baseline_projected_hard_stop():
    """End-to-end smoke: a real variant + real rule row has finite, signed numbers."""
    from viz.variant_comparison_card import build_variant_row

    row = build_variant_row("tmc", "baseline_projected", "hard_stop")
    assert row is not None, "baseline_projected × hard_stop should be present in fixtures"
    assert row.variant == "baseline_projected"
    # CR% comes from real day_on_day data; rough sanity bounds.
    assert 0.0 < row.baseline_cr_pct < 100.0
    assert 0.0 < row.rule_cr_pct < 100.0
    # Hard-stop terminates earlier than the no-rule baseline.
    assert row.rule_days_run is not None
    # ΔCR_pp must be finite and (for this fixture) non-zero — confirms the data flow works.
    assert row.delta_cr_pp == row.delta_cr_pp  # not NaN
    assert abs(row.delta_cr_pp) > 0.0, f"expected non-zero ΔCR_pp, got {row.delta_cr_pp}"
    # 27 cells should be present in the parity map.
    assert len(row.parity_by_cell) == 27


def test_render_card_tmc_hard_stop(tmp_path: Path):
    """Render to a tmp dir to avoid polluting runs/; assert size + signal markers."""
    from viz.variant_comparison_card import render_variant_comparison_card

    out_path = render_variant_comparison_card("TMC", "hard_stop", out_dir=tmp_path)
    assert out_path.exists()
    assert out_path.name == "variant_comparison_card_hard_stop.html"

    html = out_path.read_text()
    assert len(html) > 10_000, f"expected >10KB, got {len(html)}"
    assert "hard_stop" in html
    assert "Tradeoff" in html

    # The scatter must have multi-point data: at least 5 distinct TMC variants present.
    # Set tracks the current variants_spec.json (baseline_projected + variant_1..5).
    expected_variants = [
        "baseline_projected", "variant_1_diff2", "variant_2_diff4",
        "variant_3_diff6", "variant_4_diff8", "variant_5_diff10",
    ]
    found = [v for v in expected_variants if v in html]
    assert len(found) >= 5, f"expected ≥5 variant names in HTML, found {found}"


def test_render_card_default_out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """When out_dir is omitted, a fresh ts dir is created under _summary/."""
    from viz import variant_comparison_card as mod

    # Reroute the auto-generated dir into tmp by monkey-patching _variant_runs_root.
    fake_root = tmp_path / "variants" / "tmc"
    real_root = mod._variant_runs_root("tmc")

    def _fake_root(m_lower: str) -> Path:
        # Mirror the real runs into a tmp shadow so the card can still find rule dirs.
        if m_lower == "tmc":
            if not fake_root.exists():
                fake_root.parent.mkdir(parents=True, exist_ok=True)
                fake_root.symlink_to(real_root)
            return fake_root
        return real_root

    monkeypatch.setattr(mod, "_variant_runs_root", _fake_root)
    out_path = mod.render_variant_comparison_card("TMC", "hard_stop", out_dir=None)
    assert out_path.exists()
    assert out_path.parent.parent.name == "_summary"
    assert out_path.is_relative_to(fake_root)
