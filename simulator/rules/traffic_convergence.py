"""Rule (3) — stop at 80% (configurable) traffic convergence.

Mechanism: each day, compute the share of expected traffic (joint_cell_pmf-weighted)
that has converged. Once that share crosses the threshold, force-decide every
remaining cell using V1's threshold rule (same terminal-decision logic as HardStop).
Fires at most once per run.
"""
from __future__ import annotations

from typing import Any, Dict, List

from shared.archetype_schema import Archetype
from .base import (
    ConvergenceRule,
    cell_grid,
    coalesce_cum_rates,
    evaluate_v1_decision,
    force_terminate_cell,
    list_signal_tuples,
    update_experiment_status,
)


class TrafficConvergenceStop(ConvergenceRule):
    name = "traffic_convergence"

    def __init__(
        self,
        *,
        threshold: float = 0.7,
        optimizing_metric: str = "conversion_rate",
        sufficing_metric: str = "prepaid",
        optimizing_threshold: float = 0.01,
        sufficing_threshold: float = 0.015,
    ) -> None:
        self.threshold = threshold
        self.optimizing_metric = optimizing_metric
        self.sufficing_metric = sufficing_metric
        self.optimizing_threshold = optimizing_threshold
        self.sufficing_threshold = sufficing_threshold
        self._triggered = False
        self._trigger_day: int | None = None

    def config(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "threshold": self.threshold,
            "optimizing_threshold": self.optimizing_threshold,
            "sufficing_threshold": self.sufficing_threshold,
        }

    def apply(
        self,
        state: Dict[str, Any],
        day: int,
        archetype: Archetype,
    ) -> List[Dict[str, Any]]:
        if self._triggered:
            return []

        converged = state["converged_signals"]
        if not converged:
            return []

        pmf = archetype.joint_cell_pmf
        share = sum(pmf.get(sig, 0.0) for sig in converged)
        if share < self.threshold:
            return []

        self._triggered = True
        self._trigger_day = day

        action_names = state["action_names"]
        audit: List[Dict[str, Any]] = []
        for sig in list_signal_tuples(state):
            if sig in converged:
                continue
            sub = cell_grid(state, sig)
            sub = coalesce_cum_rates(
                sub,
                optimizing_metric=self.optimizing_metric,
                sufficing_metric=self.sufficing_metric,
            )
            winner = evaluate_v1_decision(
                sub,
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
                    "trigger_traffic_share": share,
                    "threshold": self.threshold,
                },
            )
            audit.append(entry)

        if audit:
            update_experiment_status(state)
        return audit
