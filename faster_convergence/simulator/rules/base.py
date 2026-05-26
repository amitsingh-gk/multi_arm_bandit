"""Convergence-rule base class + the force-terminate utility shared by all rules.

`force_terminate_cell` mirrors V1's convergence-write protocol at
`MAB_prod/mab_production_code_redesigned.py:1822-1907`. The rules don't reach
into V1 directly — they go through this helper so the state shape stays
identical to a "natural" V1 convergence (any downstream reader of `state`
can't tell the difference).
"""
from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple, Union

import numpy as np
import pandas as pd

sys.path.insert(0, str((Path(__file__).resolve().parents[3] / "MAB_prod")))
from mab_production_code_redesigned import MABOptimizer  # type: ignore

from shared.archetype_schema import Archetype


SignalTuple = Tuple[Any, ...]
WinnerAction = Union[Tuple[Any, ...], str]  # treatment tuple or the literal 'control'


class ConvergenceRule(ABC):
    """Applied after V1.update_arm each day. May force-terminate in-progress cells."""

    name: str = "abstract"

    @abstractmethod
    def apply(
        self,
        state: Dict[str, Any],
        day: int,
        archetype: Archetype,
    ) -> List[Dict[str, Any]]:
        """Mutate `state` in-place. Return one audit dict per cell touched."""
        ...

    def config(self) -> Dict[str, Any]:
        """Rule config to embed in meta.json. Default: just the name."""
        return {"name": self.name}


def _is_control_row(row: pd.Series, action_names: List[str]) -> bool:
    return all(row[a] == "control" for a in action_names)


def coalesce_cum_rates(
    df: pd.DataFrame,
    *,
    optimizing_metric: str = "conversion_rate",
    sufficing_metric: str = "prepaid",
) -> pd.DataFrame:
    """Ensure the rate columns named by ``optimizing_metric`` / ``sufficing_metric``
    hold cumulative values before passing the frame to ``evaluate_v1_decision``.

    V1 maintains cumulative CR as the uppercase ``CR`` column and cumulative
    prepaid-rate as ``Prepaid``; the daily lowercase columns ``conversion_rate``
    and ``prepaid`` are 0 between updates (V1 writes only the day's rate there,
    which is reset to 0 once the daily ``update_arm`` accumulates it).

    Resolution order, per metric column:
      1. If the metric column already has non-zero values (synthetic test grids),
         return the frame unchanged.
      2. If the corresponding uppercase column (``CR``/``Prepaid``) exists, copy it.
      3. Else compute from ``orders/requests`` / ``prepaid_orders/orders``.
    """
    # Uppercase column is named after what it CONTAINS, not the optimising/sufficing
    # role — `CR` always holds cum-conversion-rate, `Prepaid` always holds cum-prepaid-rate.
    # So map by metric NAME (semantic), not by the caller's role assignment, otherwise
    # Portronics (optimising=prepaid) gets CR values written into its prepaid column.
    _UPPER_BY_NAME = {"conversion_rate": "CR", "prepaid": "Prepaid"}
    metric_to_upper = {
        m: _UPPER_BY_NAME.get(m, m.upper())
        for m in (optimizing_metric, sufficing_metric)
    }
    if all(c in df.columns and df[c].abs().sum() > 0 for c in (optimizing_metric, sufficing_metric)):
        return df
    out = df.copy()
    for metric, upper in metric_to_upper.items():
        if metric in out.columns and out[metric].abs().sum() > 0:
            continue
        if upper in df.columns:
            out[metric] = df[upper].astype(float)
            continue
        # Synthesise from cum counts: which formula depends on the metric's NAME
        # (semantic), not its role. conversion_rate = orders/requests;
        # prepaid = prepaid_orders/orders. Unknown metric names fall back to CR formula.
        if metric == "prepaid":
            ord_ = out["orders"]
            prep_o = out["prepaid_orders"] if "prepaid_orders" in out.columns else pd.Series(0, index=out.index)
            out[metric] = (prep_o / ord_.where(ord_ > 0, 1)).where(ord_ > 0, 0.0)
        else:
            req = out["requests"]
            ord_ = out["orders"]
            out[metric] = (ord_ / req.where(req > 0, 1)).where(req > 0, 0.0)
    return out


def evaluate_v1_decision(
    cell_grid: pd.DataFrame,
    *,
    action_names: List[str],
    optimizing_metric: str,
    sufficing_metric: str,
    optimizing_threshold: float,
    sufficing_threshold: float,
) -> WinnerAction:
    """V1's threshold rule, applied to one cell's cumulative state.

    Returns the action tuple of the best-treatment if any treatment beats control by
    BOTH thresholds; otherwise returns the literal 'control'. Mirrors V1's logic at
    `:1865-1907` ("all candidates have enough orders" branch) but ignores the
    `min_orders` requirement — the caller is forcing a decision now regardless of
    whether V1 would have considered the cell ready.
    """
    is_control_mask = cell_grid[action_names].apply(
        lambda r: all(v == "control" for v in r), axis=1
    )
    control = cell_grid[is_control_mask]
    if control.empty:
        return "control"
    control_opt = float(control[optimizing_metric].iloc[0])
    control_suf = float(control[sufficing_metric].iloc[0])

    treatments = cell_grid[~is_control_mask]
    if treatments.empty:
        return "control"

    beats = treatments[
        (treatments[optimizing_metric] - control_opt >= optimizing_threshold)
        # Sufficing is a guardrail: pass as long as it doesn't drop by more than the threshold.
        & (treatments[sufficing_metric] - control_suf >= -sufficing_threshold)
    ]
    if beats.empty:
        return "control"
    best = beats.loc[beats[optimizing_metric].idxmax()]
    return tuple(best[a] for a in action_names)


def force_terminate_cell(
    state: Dict[str, Any],
    signal_tuple: SignalTuple,
    winner_action: WinnerAction,
    *,
    rule_name: str,
    extra_history_fields: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Force this cell to converge, writing the same state shape V1 writes naturally.

    Side-effects on `state`:
      - `grid.population_percentage` updated for the cell's rows.
      - `signal_tuple` added to `state['converged_signals']`.
      - `state['best_arms'][signal_tuple]` set.
      - `state['eliminated_arms'][signal_tuple]` populated with all non-winner arms.
      - A `history` entry is appended.

    Returns the audit dict (also embedded in history).
    """
    grid: pd.DataFrame = state["grid"]
    signal_names: List[str] = state["signal_names"]
    action_names: List[str] = state["action_names"]
    control_share: float = float(state["control_population_percentage"])

    cell_mask = pd.Series(True, index=grid.index)
    for sn, sv in zip(signal_names, signal_tuple):
        cell_mask &= grid[sn] == sv
    cell_rows = grid[cell_mask]
    if cell_rows.empty:
        raise ValueError(f"No grid rows for signal_tuple={signal_tuple}")

    is_control_mask = cell_rows[action_names].apply(
        lambda r: all(v == "control" for v in r), axis=1
    )
    control_idx = cell_rows[is_control_mask].index
    treatment_rows = cell_rows[~is_control_mask]

    eliminated = state.setdefault("eliminated_arms", {}).setdefault(signal_tuple, set())

    if winner_action == "control":
        for idx in treatment_rows.index:
            grid.at[idx, "population_percentage"] = 0.0
            arm_id = tuple(grid.at[idx, a] for a in action_names)
            eliminated.add(arm_id)
        for idx in control_idx:
            grid.at[idx, "population_percentage"] = 1.0
        state["best_arms"][signal_tuple] = {a: "control" for a in action_names}
        winner_repr: WinnerAction = "control"
    else:
        winner_tuple = tuple(winner_action)
        winner_idx_match = treatment_rows.index[
            treatment_rows[action_names].apply(
                lambda r: tuple(r[a] for a in action_names) == winner_tuple, axis=1
            )
        ]
        if len(winner_idx_match) == 0:
            raise ValueError(
                f"winner_action={winner_action} not found in cell {signal_tuple} "
                f"treatment rows. action_names={action_names}, "
                f"available={[tuple(r[a] for a in action_names) for _, r in treatment_rows.iterrows()]}"
            )
        winner_idx = winner_idx_match[0]
        for idx in treatment_rows.index:
            if idx == winner_idx:
                grid.at[idx, "population_percentage"] = 1.0 - control_share
            else:
                grid.at[idx, "population_percentage"] = 0.0
                arm_id = tuple(grid.at[idx, a] for a in action_names)
                eliminated.add(arm_id)
        for idx in control_idx:
            grid.at[idx, "population_percentage"] = control_share
        state["best_arms"][signal_tuple] = {
            a: grid.at[winner_idx, a] for a in action_names
        }
        winner_repr = winner_tuple

    state["converged_signals"].add(signal_tuple)

    audit = {
        "timestamp": datetime.now().isoformat(),
        "action": "rule_force_terminate",
        "rule": rule_name,
        "signal_group": signal_tuple,
        "winner": winner_repr,
    }
    if extra_history_fields:
        audit.update(extra_history_fields)
    state.setdefault("history", []).append(audit)
    return audit


def update_experiment_status(state: Dict[str, Any]) -> None:
    """Convenience wrapper: refresh `state['status']` after rule mutations."""
    MABOptimizer._check_and_update_experiment_status(state)


def list_signal_tuples(state: Dict[str, Any]) -> List[SignalTuple]:
    """Distinct cell signal tuples present in the grid, in stable order."""
    grid = state["grid"]
    signal_names = state["signal_names"]
    cells = grid[signal_names].drop_duplicates().itertuples(index=False, name=None)
    return list(cells)


def cell_grid(state: Dict[str, Any], signal_tuple: SignalTuple) -> pd.DataFrame:
    grid = state["grid"]
    signal_names = state["signal_names"]
    mask = pd.Series(True, index=grid.index)
    for sn, sv in zip(signal_names, signal_tuple):
        mask &= grid[sn] == sv
    return grid[mask]


def cumulative_orders_for_cell(state: Dict[str, Any], signal_tuple: SignalTuple) -> int:
    return int(cell_grid(state, signal_tuple)["orders"].sum())
