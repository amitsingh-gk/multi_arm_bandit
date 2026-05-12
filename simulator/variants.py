"""Variant generation: synthesize alternate-behavior archetypes from a base merchant.

Lets the same merchant's volume profile, funnel rates, joint cell PMF, signal
marginals, and merchant-wide action truth carry through unchanged, while the
per-(cell, action) signal_action_truth is rebuilt from a winner-per-cell spec.
The result is an archetype whose "true best arm" in each cell is known, so it
can be used as ground truth for testing convergence rules.

m base merchants × n behavior variants → m·n test beds.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, Tuple

from shared.archetype_schema import (
    Archetype, Cell, Action, SignalActionTruth, _encode_key,
)


def make_variant(
    base: Archetype,
    winner_per_cell: Dict[Cell, Action],
    lift_pp: float,
) -> Archetype:
    """Synthesize an alternate-behavior archetype on top of `base`'s structure.

    For each cell the winner action's CR = `merchant_wide.cr + lift_pp` (clipped
    to [0, 1]); every other action keeps its merchant-wide CR. Prepaid rates
    copy from merchant-wide unchanged. historical_weight=0 on every pair (the
    truth is synthetic).

    Volume profile, funnel rates, joint_cell_pmf, signal marginals, and
    merchant_wide_action_truth all carry over from `base`.

    Args:
        base: The donor archetype contributing volume/structure.
        winner_per_cell: Must cover every cell in `base.joint_cell_pmf` exactly
            once; each winner action must exist in `base.merchant_wide_action_truth`.
        lift_pp: Strictly positive CR boost for the chosen winner, in absolute
            probability units (e.g. 0.02 = +2 percentage points).

    Returns:
        A new Archetype with provenance.variant_of = base.merchant_name,
        provenance.winner_per_cell, provenance.lift_pp, and
        provenance.fitted_from_history = False so sanity tests skip it.

    Raises:
        ValueError: lift_pp ≤ 0; winner_per_cell does not cover the cell space
            exactly; a winner action is not in merchant_wide_action_truth.
    """
    if lift_pp <= 0:
        raise ValueError(f"lift_pp must be positive, got {lift_pp}")

    base_cells = set(base.joint_cell_pmf.keys())
    spec_cells = set(winner_per_cell.keys())
    if base_cells != spec_cells:
        missing = base_cells - spec_cells
        extra = spec_cells - base_cells
        raise ValueError(
            f"winner_per_cell must cover exactly the cells of base "
            f"(missing={sorted(missing)}, extra={sorted(extra)})"
        )

    known_actions = set(base.merchant_wide_action_truth.keys())
    unknown = {
        cell: action for cell, action in winner_per_cell.items()
        if action not in known_actions
    }
    if unknown:
        raise ValueError(
            f"winner actions not present in base.merchant_wide_action_truth: {unknown}"
        )

    signal_action_truth: Dict[Tuple[Cell, Action], SignalActionTruth] = {}
    for cell in base_cells:
        winner = winner_per_cell[cell]
        for action, mw in base.merchant_wide_action_truth.items():
            cr = mw.cr + lift_pp if action == winner else mw.cr
            cr = min(1.0, max(0.0, cr))
            signal_action_truth[(cell, action)] = SignalActionTruth(
                cr=float(cr),
                prepaid_rate=float(mw.prepaid_rate),
                n_requests=0,
                historical_weight=0.0,
            )

    new_provenance = dict(base.provenance)
    new_provenance.update({
        "fitted_from_history": False,
        "variant_of": base.merchant_name,
        "variant_lift_pp": float(lift_pp),
        "variant_winner_per_cell": {
            _encode_key(cell): _encode_key(action)
            for cell, action in winner_per_cell.items()
        },
    })

    return Archetype(
        merchant_id=base.merchant_id,
        merchant_name=f"{base.merchant_name} [variant]",
        flag_meanings=dict(base.flag_meanings),
        daily_total_requests=replace(base.daily_total_requests),
        daily_signal_population_rate=replace(base.daily_signal_population_rate),
        daily_eligible_among_populated_rate=replace(base.daily_eligible_among_populated_rate),
        joint_cell_pmf=dict(base.joint_cell_pmf),
        signal_marginal_pmf={k: dict(v) for k, v in base.signal_marginal_pmf.items()},
        signal_cr_marginal={k: dict(v) for k, v in base.signal_cr_marginal.items()},
        signal_action_truth=signal_action_truth,
        merchant_wide_action_truth={
            k: replace(v) for k, v in base.merchant_wide_action_truth.items()
        },
        provenance=new_provenance,
    )
