"""Variant generation: synthesize alternate-behavior archetypes from a base merchant.

Lets the same merchant's volume profile, funnel rates, joint cell PMF, signal
marginals, and merchant-wide action truth carry through unchanged, while the
per-(cell, action) signal_action_truth is rebuilt by *swapping* CR + prepaid
values between the cell's current top-CR arm and the spec's chosen winner.

There is no synthetic uplift: total CR mass per cell is preserved. In cells
where the spec winner equals the base's top-CR arm, the cell is copied verbatim
from base. In cells where they differ, the two arms exchange CR and prepaid.

m base merchants × n swap-set variants → m·n test beds with known ground truth.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, Tuple

from shared.archetype_schema import (
    Archetype, Cell, Action, SignalActionTruth, _encode_key,
)


def _cell_top_arm(base: Archetype, cell: Cell) -> Action:
    """Return the action with the highest observed CR for `cell` in `base`."""
    best_action = None
    best_cr = -1.0
    for action in base.merchant_wide_action_truth.keys():
        sat = base.signal_action_truth.get((cell, action))
        if sat is None:
            continue
        if sat.cr > best_cr:
            best_cr = sat.cr
            best_action = action
    if best_action is None:
        raise ValueError(f"no signal_action_truth entries for cell {cell}")
    return best_action


def make_variant(
    base: Archetype,
    winner_per_cell: Dict[Cell, Action],
) -> Archetype:
    """Synthesize a swap-based variant on top of `base`'s structure.

    For each cell, if `winner_per_cell[cell]` equals the base's top-CR arm in
    that cell, the cell's per-arm signal_action_truth is copied verbatim. If
    they differ, CR + prepaid are swapped between the base top-CR arm and the
    spec winner, so the spec winner becomes the new top-CR arm with the
    displaced arm's values. No uplift is applied.

    historical_weight is zeroed on every emitted pair since the truth is
    synthetic (the values come from real observation but the assignment is
    not).

    Volume profile, funnel rates, joint_cell_pmf, signal marginals, and
    merchant_wide_action_truth all carry over from `base`.

    Args:
        base: The donor archetype contributing volume/structure and the
            per-(cell, action) CR + prepaid values being permuted.
        winner_per_cell: Must cover every cell in `base.joint_cell_pmf` exactly
            once; each winner action must exist in
            `base.merchant_wide_action_truth`.

    Returns:
        A new Archetype with provenance.variant_of = base.merchant_name,
        provenance.variant_winner_per_cell, provenance.variant_flipped_cells,
        provenance.variant_n_flipped_cells, and
        provenance.fitted_from_history = False so sanity tests skip it.

    Raises:
        ValueError: winner_per_cell does not cover the cell space exactly, or
            a winner action is not in merchant_wide_action_truth.
    """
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
    flipped_cells: List[Cell] = []
    for cell in base_cells:
        spec_winner = winner_per_cell[cell]
        base_top = _cell_top_arm(base, cell)
        if spec_winner == base_top:
            for action in known_actions:
                src = base.signal_action_truth.get((cell, action))
                if src is None:
                    continue
                signal_action_truth[(cell, action)] = SignalActionTruth(
                    cr=float(src.cr),
                    prepaid_rate=float(src.prepaid_rate),
                    n_requests=0,
                    historical_weight=0.0,
                )
            continue

        top_src = base.signal_action_truth[(cell, base_top)]
        winner_src = base.signal_action_truth[(cell, spec_winner)]
        for action in known_actions:
            src = base.signal_action_truth.get((cell, action))
            if src is None:
                continue
            if action == base_top:
                cr, prep = winner_src.cr, winner_src.prepaid_rate
            elif action == spec_winner:
                cr, prep = top_src.cr, top_src.prepaid_rate
            else:
                cr, prep = src.cr, src.prepaid_rate
            signal_action_truth[(cell, action)] = SignalActionTruth(
                cr=float(cr),
                prepaid_rate=float(prep),
                n_requests=0,
                historical_weight=0.0,
            )
        flipped_cells.append(cell)

    new_provenance = dict(base.provenance)
    new_provenance.update({
        "fitted_from_history": False,
        "variant_of": base.merchant_name,
        "variant_winner_per_cell": {
            _encode_key(cell): _encode_key(action)
            for cell, action in winner_per_cell.items()
        },
        "variant_n_flipped_cells": len(flipped_cells),
        "variant_flipped_cells": [_encode_key(c) for c in flipped_cells],
    })
    new_provenance.pop("variant_lift_pp", None)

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
