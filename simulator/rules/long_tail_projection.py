"""Rule (4) — long-tail projection via signal-marginal best.

Mechanism: identify the top N cells by archetype traffic (`joint_cell_pmf`).
Wait until all of them have converged in V1 sense. Then for every still-in-progress
cell, project a winner using per-signal aggregates over all converged cells:

  1. For each unconverged cell c with signals (S1=v1, S2=v2, S3=v3), build up to 3
     candidate signal-marginals — one per signal — by aggregating per-arm requests/
     orders/prepaid_orders across all converged cells whose signal-i value matches v_i.
  2. Pick the signal-marginal with the highest aggregate orders (most data backing).
  3. Apply V1's threshold rule (evaluate_v1_decision) on that aggregate to pick the
     winner. Treatments must beat control by both thresholds; otherwise control wins.
  4. Force-terminate the cell with that winner.

If a cell has no candidate marginals (no converged cell matches any of its signal
values — unlikely once 5+ cells have converged), it falls back to V1's threshold
rule applied to the aggregate of *all* converged cells. If that also fails, the
cell stays in_progress (rule does nothing for that cell).

Rejects V1's "each cell is independent" assumption: for long-tail cells, V1's data
is too thin to converge, but the same-signal aggregates across cells we *do* have
data for are usually enough to call a winner. Fires once per run.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from shared.archetype_schema import Archetype
from .base import (
    ConvergenceRule,
    SignalTuple,
    cell_grid,
    evaluate_v1_decision,
    force_terminate_cell,
    list_signal_tuples,
    update_experiment_status,
)


class LongTailProjection(ConvergenceRule):
    name = "long_tail_projection"

    def __init__(
        self,
        *,
        top_n: int = 5,
        optimizing_metric: str = "conversion_rate",
        sufficing_metric: str = "prepaid",
        optimizing_threshold: float = 0.01,
        sufficing_threshold: float = 0.015,
    ) -> None:
        self.top_n = top_n
        self.optimizing_metric = optimizing_metric
        self.sufficing_metric = sufficing_metric
        self.optimizing_threshold = optimizing_threshold
        self.sufficing_threshold = sufficing_threshold
        self._fired = False
        self._trigger_day: Optional[int] = None

    def config(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "top_n": self.top_n,
            "optimizing_threshold": self.optimizing_threshold,
            "sufficing_threshold": self.sufficing_threshold,
        }

    def _aggregate_per_arm(
        self,
        state: Dict[str, Any],
        cells: List[SignalTuple],
        action_names: List[str],
    ) -> Optional[pd.DataFrame]:
        """Sum requests/orders/prepaid_orders across `cells`, then recompute CR/prepaid."""
        if not cells:
            return None
        sub_frames = [cell_grid(state, c) for c in cells]
        concat = pd.concat(sub_frames, ignore_index=True)
        agg_dict = {"requests": ("requests", "sum"), "orders": ("orders", "sum")}
        if "prepaid_orders" in concat.columns:
            agg_dict["prepaid_orders"] = ("prepaid_orders", "sum")
        agg = concat.groupby(action_names, as_index=False).agg(**agg_dict)
        agg[self.optimizing_metric] = agg["orders"] / agg["requests"].replace(0, 1)
        if "prepaid_orders" in agg.columns:
            agg[self.sufficing_metric] = agg["prepaid_orders"] / agg["orders"].replace(0, 1)
        else:
            agg[self.sufficing_metric] = 0.0
        return agg

    def apply(
        self,
        state: Dict[str, Any],
        day: int,
        archetype: Archetype,
    ) -> List[Dict[str, Any]]:
        if self._fired:
            return []

        top_cells = sorted(archetype.joint_cell_pmf.items(), key=lambda kv: -kv[1])[: self.top_n]
        top_set = {c for c, _ in top_cells}
        converged = state["converged_signals"]
        if not all(c in converged for c in top_set):
            return []

        self._fired = True
        self._trigger_day = day

        signal_names: List[str] = state["signal_names"]
        action_names: List[str] = state["action_names"]
        all_cells = list_signal_tuples(state)
        converged_cells = sorted(converged)

        signal_agg: Dict[Tuple[int, Any], pd.DataFrame] = {}
        signal_total_orders: Dict[Tuple[int, Any], int] = {}
        for sn_idx in range(len(signal_names)):
            for sv in {c[sn_idx] for c in all_cells}:
                matching = [c for c in converged_cells if c[sn_idx] == sv]
                agg = self._aggregate_per_arm(state, matching, action_names)
                if agg is None or len(agg) == 0:
                    continue
                signal_agg[(sn_idx, sv)] = agg
                signal_total_orders[(sn_idx, sv)] = int(agg["orders"].sum())

        all_converged_agg = self._aggregate_per_arm(state, converged_cells, action_names)

        audit: List[Dict[str, Any]] = []
        for sig in all_cells:
            if sig in converged:
                continue

            candidates: List[Tuple[int, int, pd.DataFrame]] = []
            for sn_idx, sv in enumerate(sig):
                key = (sn_idx, sv)
                if key in signal_agg:
                    candidates.append((signal_total_orders[key], sn_idx, signal_agg[key]))

            if candidates:
                candidates.sort(key=lambda x: -x[0])
                picked_orders, picked_sn_idx, picked_agg = candidates[0]
                projection_basis = signal_names[picked_sn_idx]
                projection_value = sig[picked_sn_idx]
            elif all_converged_agg is not None:
                picked_orders = int(all_converged_agg["orders"].sum())
                picked_agg = all_converged_agg
                projection_basis = "all_converged"
                projection_value = None
            else:
                continue

            winner = evaluate_v1_decision(
                picked_agg,
                action_names=action_names,
                optimizing_metric=self.optimizing_metric,
                sufficing_metric=self.sufficing_metric,
                optimizing_threshold=self.optimizing_threshold,
                sufficing_threshold=self.sufficing_threshold,
            )

            entry = force_terminate_cell(
                state, sig, winner,
                rule_name=self.name,
                extra_history_fields={
                    "trigger_day": day,
                    "n_top_converged": len(top_set),
                    "n_total_converged_at_trigger": len(converged_cells),
                    "projection_basis": projection_basis,
                    "projection_value": projection_value,
                    "projection_orders": picked_orders,
                    "projected_winner": winner,
                },
            )
            audit.append(entry)

        if audit:
            update_experiment_status(state)
        return audit
