"""Tests for archetype_lab/variants.py.

Variants are alternate-behavior archetypes built on top of a base merchant's
volume/structure profile. The (cell, action) signal_action_truth is rebuilt by
swapping CR + prepaid between the cell's top-CR arm and the spec winner — no
synthetic uplift.
"""
import pytest

from shared.archetype_schema import Archetype
from archetype_lab.fitting import fit_archetype
from archetype_lab.variants import _cell_top_arm, make_variant
# simulator.runner is still in simulator/ in Phase 2; moves to evaluation/runner in Phase 3.
from simulator.runner import run_simulation


@pytest.fixture(scope="module")
def base_archetype(signals_csv, experiment_csv, tmc_flag_meanings) -> Archetype:
    return fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)


def _winners_match_base_top(archetype: Archetype) -> dict:
    """A spec where every cell's winner == the cell's top-CR arm — no swaps occur."""
    return {cell: _cell_top_arm(archetype, cell) for cell in archetype.joint_cell_pmf.keys()}


def _winners_swap_first_cell(archetype: Archetype) -> tuple:
    """Spec that swaps exactly one cell: pick the alphabetically-first cell and a
    non-top arm as its new winner. Returns (winner_per_cell, swapped_cell, base_top, new_winner)."""
    cells = sorted(archetype.joint_cell_pmf.keys())
    target = cells[0]
    base_top = _cell_top_arm(archetype, target)
    arms = list(archetype.merchant_wide_action_truth.keys())
    new_winner = next(a for a in arms if a != base_top)
    winners = {cell: _cell_top_arm(archetype, cell) for cell in cells}
    winners[target] = new_winner
    return winners, target, base_top, new_winner


def test_make_variant_carries_volume_and_structure(base_archetype):
    """Volume params, funnel rates, joint cell PMF, signal marginals, mw truth all copy from base."""
    v = make_variant(base_archetype, _winners_match_base_top(base_archetype))

    assert v.daily_total_requests == base_archetype.daily_total_requests
    assert v.daily_signal_population_rate == base_archetype.daily_signal_population_rate
    assert v.daily_eligible_among_populated_rate == base_archetype.daily_eligible_among_populated_rate
    assert v.joint_cell_pmf == base_archetype.joint_cell_pmf
    assert v.signal_marginal_pmf == base_archetype.signal_marginal_pmf
    assert v.merchant_wide_action_truth == base_archetype.merchant_wide_action_truth
    assert v.flag_meanings == base_archetype.flag_meanings


def test_no_swap_when_winner_equals_base_top(base_archetype):
    """If every spec winner == base top arm, signal_action_truth values match base
    (historical_weight zeroed, n_requests zeroed; CR + prepaid identical)."""
    v = make_variant(base_archetype, _winners_match_base_top(base_archetype))
    for (cell, action), sat in v.signal_action_truth.items():
        base_sat = base_archetype.signal_action_truth[(cell, action)]
        assert abs(sat.cr - base_sat.cr) < 1e-12
        assert abs(sat.prepaid_rate - base_sat.prepaid_rate) < 1e-12
        assert sat.historical_weight == 0.0
        assert sat.n_requests == 0
    assert v.provenance["variant_n_flipped_cells"] == 0
    assert v.provenance["variant_flipped_cells"] == []


def test_swap_exchanges_cr_and_prepaid(base_archetype):
    """A single-cell swap: target_cell's top-CR arm and the spec winner exchange CR + prepaid."""
    winners, target, base_top, new_winner = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)

    base_top_sat = base_archetype.signal_action_truth[(target, base_top)]
    new_winner_base_sat = base_archetype.signal_action_truth[(target, new_winner)]
    out_top = v.signal_action_truth[(target, base_top)]
    out_winner = v.signal_action_truth[(target, new_winner)]

    assert abs(out_top.cr - new_winner_base_sat.cr) < 1e-12
    assert abs(out_top.prepaid_rate - new_winner_base_sat.prepaid_rate) < 1e-12
    assert abs(out_winner.cr - base_top_sat.cr) < 1e-12
    assert abs(out_winner.prepaid_rate - base_top_sat.prepaid_rate) < 1e-12


def test_swap_preserves_cr_mass_in_swapped_cell(base_archetype):
    """Total CR across arms in a swapped cell is preserved (it's a permutation)."""
    winners, target, _base_top, _new_winner = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)
    actions = list(base_archetype.merchant_wide_action_truth.keys())
    base_sum = sum(base_archetype.signal_action_truth[(target, a)].cr for a in actions)
    variant_sum = sum(v.signal_action_truth[(target, a)].cr for a in actions)
    assert abs(base_sum - variant_sum) < 1e-12


def test_swap_marks_winner_as_new_top(base_archetype):
    """After a swap, the spec winner is the cell's top-CR arm."""
    winners, target, _base_top, new_winner = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)
    assert _cell_top_arm(v, target) == new_winner


def test_unswapped_cells_unchanged(base_archetype):
    """Cells whose winner matches base top are bit-identical to base CR + prepaid."""
    winners, target, _b, _n = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)
    for cell in base_archetype.joint_cell_pmf:
        if cell == target:
            continue
        for action in base_archetype.merchant_wide_action_truth:
            base_sat = base_archetype.signal_action_truth[(cell, action)]
            out_sat = v.signal_action_truth[(cell, action)]
            assert abs(out_sat.cr - base_sat.cr) < 1e-12, f"{cell} {action}"
            assert abs(out_sat.prepaid_rate - base_sat.prepaid_rate) < 1e-12


def test_provenance_marks_synthetic_with_flip_metadata(base_archetype):
    winners, target, _b, _n = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)
    assert v.provenance["fitted_from_history"] is False
    assert v.provenance["variant_of"] == base_archetype.merchant_name
    assert v.provenance["variant_n_flipped_cells"] == 1
    assert v.provenance["variant_flipped_cells"] == ["|".join(target)]
    assert "variant_winner_per_cell" in v.provenance
    assert "variant_lift_pp" not in v.provenance


def test_make_variant_rejects_missing_cells(base_archetype):
    cells = list(base_archetype.joint_cell_pmf.keys())
    spec = {cell: (0, 0) for cell in cells[:-1]}  # one cell short
    with pytest.raises(ValueError, match="winner_per_cell must cover"):
        make_variant(base_archetype, spec)


def test_make_variant_rejects_unknown_action(base_archetype):
    cells = list(base_archetype.joint_cell_pmf.keys())
    spec = {cell: (9, 9) for cell in cells}  # arm doesn't exist
    with pytest.raises(ValueError, match="not present in"):
        make_variant(base_archetype, spec)


def test_make_variant_runs_through_simulation(base_archetype, spg_csv):
    """Variant should plug into run_simulation cleanly."""
    v = make_variant(base_archetype, _winners_match_base_top(base_archetype))
    result = run_simulation(v, max_days=5, seed=42, spg_path=spg_csv)
    assert result["days_run"] == 5 or result["status"] == "completed"
    grid = result["final_state"]["grid"]
    assert len(grid) == 27 * 5


def test_make_variant_round_trips_to_disk(base_archetype, tmp_path):
    """Variant survives JSON round-trip with synthetic provenance intact."""
    winners, target, _b, _n = _winners_swap_first_cell(base_archetype)
    v = make_variant(base_archetype, winners)
    p = tmp_path / "variant.json"
    v.to_json(p)
    again = Archetype.from_json(p)
    assert again.provenance["fitted_from_history"] is False
    assert again.provenance["variant_n_flipped_cells"] == 1
    cell0 = target
    actions = list(base_archetype.merchant_wide_action_truth.keys())
    for a in actions:
        assert (
            abs(again.signal_action_truth[(cell0, a)].cr - v.signal_action_truth[(cell0, a)].cr) < 1e-12
        )
