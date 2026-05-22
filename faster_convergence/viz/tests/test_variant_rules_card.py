"""Tests for viz/variant_rules_card.py against on-disk TMC fixtures."""
from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TMC_VARIANT = REPO / "runs" / "tmc" / "variants" / "baseline_projected"

needs_tmc_data = pytest.mark.skipif(
    not TMC_VARIANT.exists(),
    reason="runs/tmc/variants/baseline_projected/ not present in this checkout",
)


@needs_tmc_data
def test_render_card_tmc_baseline_projected(tmp_path: Path):
    """Render to a tmp dir; assert size + that all 3 rules + baseline + headers show up."""
    from viz.variant_rules_card import render_variant_rules_card

    out_path = render_variant_rules_card("TMC", "baseline_projected", out_dir=tmp_path)
    assert out_path.exists()
    assert out_path.name == "variant_rules_card.html"

    html = out_path.read_text(encoding="utf-8")
    assert len(html) > 10_000, f"expected >10KB, got {len(html)}"

    # All three rules + the variant + the baseline reference must be named.
    for needle in ("hard_stop", "traffic_convergence", "long_tail_projection",
                   "baseline_projected", "V1 baseline", "ΔCR_pp", "<table"):
        assert needle in html, f"missing {needle!r} in rendered HTML"


@needs_tmc_data
def test_render_card_default_out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """When out_dir is omitted, writes to runs/<m>/variants/<variant>/variant_rules_card.html.

    We redirect REPO so the default path lands in tmp; the run-finding logic walks
    `REPO / runs / variants / ...` so monkeypatching REPO is enough.
    """
    from viz import variant_rules_card as mod

    # Mirror the real variant tree into tmp via symlink.
    fake_repo = tmp_path / "repo"
    (fake_repo / "runs" / "tmc" / "variants").mkdir(parents=True)
    (fake_repo / "runs" / "tmc" / "variants" / "baseline_projected").symlink_to(TMC_VARIANT)

    monkeypatch.setattr(mod, "REPO", fake_repo)
    out_path = mod.render_variant_rules_card("TMC", "baseline_projected", out_dir=None)
    assert out_path.exists()
    assert out_path.name == "variant_rules_card.html"
    # parent should be the variant root (resolved through the symlink).
    assert out_path.parent.name == "baseline_projected"


def test_build_per_cell_row_marks_diff_when_rule_winner_differs():
    """Pure-logic check on the per-cell row helper — no I/O."""
    from viz.variant_rules_card import build_per_cell_row, RunData

    cell = ("L", "L", "L")
    base_run = RunData(
        label="V1 baseline", run_dir=Path("/tmp/base"), meta={}, days_run=60,
        cr_pct=0.0, prepaid_pct=0.0, daily=None,  # type: ignore[arg-type]
        terminal={cell: {"state": "treatment_winner", "winner": ("0", "1")}},
    )
    rule_run = RunData(
        label="hard_stop", run_dir=Path("/tmp/rule"), meta={}, days_run=20,
        cr_pct=0.0, prepaid_pct=0.0, daily=None,  # type: ignore[arg-type]
        terminal={cell: {"state": "treatment_winner", "winner": ("1", "0")}},
    )
    truth = {cell: ("0", "1")}
    row = build_per_cell_row(
        cell,
        runs_by_label={"V1 baseline": base_run, "hard_stop": rule_run},
        baseline_label="V1 baseline",
        rule_labels=["hard_stop"],
        truth=truth,
    )
    assert row["S1"] == "L" and row["S2"] == "L" and row["S3"] == "L"
    assert row["V1 baseline_winner"] == "0,1"
    assert row["hard_stop_winner"] == "1,0"
    assert row["hard_stop_diff"] == "diff"
    assert row["ground_truth"] == "0,1"


def test_build_per_cell_row_marks_same_when_winners_match():
    from viz.variant_rules_card import build_per_cell_row, RunData

    cell = ("M", "M", "M")
    base_run = RunData(
        label="V1 baseline", run_dir=Path("/tmp/base"), meta={}, days_run=60,
        cr_pct=0.0, prepaid_pct=0.0, daily=None,  # type: ignore[arg-type]
        terminal={cell: {"state": "treatment_winner", "winner": ("1", "1")}},
    )
    rule_run = RunData(
        label="hard_stop", run_dir=Path("/tmp/rule"), meta={}, days_run=20,
        cr_pct=0.0, prepaid_pct=0.0, daily=None,  # type: ignore[arg-type]
        terminal={cell: {"state": "treatment_winner", "winner": ("1", "1")}},
    )
    row = build_per_cell_row(
        cell,
        runs_by_label={"V1 baseline": base_run, "hard_stop": rule_run},
        baseline_label="V1 baseline",
        rule_labels=["hard_stop"],
        truth={},
    )
    assert row["hard_stop_diff"] == "same"
    assert row["ground_truth"] == "—"  # no truth provided
