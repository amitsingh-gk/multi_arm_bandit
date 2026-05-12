"""Tests for simulator/variants.py.

Variants are alternate-behavior archetypes built on top of a base merchant's
volume/structure profile. The (cell, action) signal_action_truth is rebuilt from
a winner-per-cell spec; everything else carries through.
"""
import numpy as np
import pytest

from shared.archetype_schema import Archetype, SignalActionTruth, NormalParams
from archetype_lab.fitting import fit_archetype
from archetype_lab.variants import make_variant
# simulator.runner is still in simulator/ in Phase 2; moves to evaluation/runner in Phase 3.
from simulator.runner import run_simulation


@pytest.fixture(scope="module")
def base_archetype(signals_csv, experiment_csv, tmc_flag_meanings) -> Archetype:
    return fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)


def _all_winner(archetype: Archetype, winner_action) -> dict:
    return {cell: winner_action for cell in archetype.joint_cell_pmf.keys()}


def test_make_variant_carries_volume_and_structure(base_archetype):
    """Volume params, funnel rates, joint cell PMF, signal marginals, mw truth all copy from base."""
    winner_per_cell = _all_winner(base_archetype, (1, 1))
    v = make_variant(base_archetype, winner_per_cell, lift_pp=0.02)

    assert v.daily_total_requests == base_archetype.daily_total_requests
    assert v.daily_signal_population_rate == base_archetype.daily_signal_population_rate
    assert v.daily_eligible_among_populated_rate == base_archetype.daily_eligible_among_populated_rate
    assert v.joint_cell_pmf == base_archetype.joint_cell_pmf
    assert v.signal_marginal_pmf == base_archetype.signal_marginal_pmf
    assert v.merchant_wide_action_truth == base_archetype.merchant_wide_action_truth
    assert v.flag_meanings == base_archetype.flag_meanings


def test_make_variant_winner_gets_lift_others_at_baseline(base_archetype):
    """Winner CR == mw[winner].cr + lift_pp; non-winner CR == their mw.cr."""
    winner = (1, 1)
    winner_per_cell = _all_winner(base_archetype, winner)
    lift = 0.03
    v = make_variant(base_archetype, winner_per_cell, lift_pp=lift)

    mw = base_archetype.merchant_wide_action_truth
    for cell in base_archetype.joint_cell_pmf:
        for action in mw:
            sat = v.signal_action_truth[(cell, action)]
            expected = mw[action].cr + (lift if action == winner else 0.0)
            assert abs(sat.cr - expected) < 1e-9, f"{cell} {action}: {sat.cr} vs {expected}"
            assert sat.historical_weight == 0.0
            assert sat.n_requests == 0
            assert sat.prepaid_rate == mw[action].prepaid_rate


def test_make_variant_provenance_marks_synthetic(base_archetype):
    winner_per_cell = _all_winner(base_archetype, (0, 0))
    v = make_variant(base_archetype, winner_per_cell, lift_pp=0.02)
    assert v.provenance["fitted_from_history"] is False
    assert v.provenance["variant_of"] == base_archetype.merchant_name
    assert v.provenance["variant_lift_pp"] == 0.02
    assert "variant_winner_per_cell" in v.provenance


def test_make_variant_rejects_zero_lift(base_archetype):
    with pytest.raises(ValueError, match="lift_pp must be positive"):
        make_variant(base_archetype, _all_winner(base_archetype, (0, 0)), lift_pp=0.0)


def test_make_variant_rejects_negative_lift(base_archetype):
    with pytest.raises(ValueError, match="lift_pp must be positive"):
        make_variant(base_archetype, _all_winner(base_archetype, (0, 0)), lift_pp=-0.01)


def test_make_variant_rejects_missing_cells(base_archetype):
    cells = list(base_archetype.joint_cell_pmf.keys())
    spec = {cell: (0, 0) for cell in cells[:-1]}  # one cell short
    with pytest.raises(ValueError, match="winner_per_cell must cover"):
        make_variant(base_archetype, spec, lift_pp=0.02)


def test_make_variant_rejects_unknown_action(base_archetype):
    spec = _all_winner(base_archetype, (9, 9))  # arm doesn't exist
    with pytest.raises(ValueError, match="not present in"):
        make_variant(base_archetype, spec, lift_pp=0.02)


def test_make_variant_runs_through_simulation(base_archetype, spg_csv):
    """Variant should plug into run_simulation cleanly."""
    winner_per_cell = _all_winner(base_archetype, (1, 1))
    v = make_variant(base_archetype, winner_per_cell, lift_pp=0.02)
    result = run_simulation(v, max_days=5, seed=42, spg_path=spg_csv)
    assert result["days_run"] == 5 or result["status"] == "completed"
    grid = result["final_state"]["grid"]
    assert len(grid) == 27 * 5


def test_make_variant_round_trips_to_disk(base_archetype, tmp_path):
    """Variant survives JSON round-trip with synthetic provenance intact."""
    winner_per_cell = _all_winner(base_archetype, (0, 1))
    v = make_variant(base_archetype, winner_per_cell, lift_pp=0.05)
    p = tmp_path / "variant.json"
    v.to_json(p)
    again = Archetype.from_json(p)
    assert again.provenance["fitted_from_history"] is False
    assert again.provenance["variant_lift_pp"] == 0.05
    cell0 = next(iter(again.joint_cell_pmf))
    assert again.signal_action_truth[(cell0, (0, 1))].cr == v.signal_action_truth[(cell0, (0, 1))].cr
