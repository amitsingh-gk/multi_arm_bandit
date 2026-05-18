"""Rule (2) — hard stop at day N.

Mechanism: until day N-1, no-op (let V1 do its thing). On day N onward, force
every still-in-progress cell to a terminal decision using V1's threshold rule on
cumulative grid stats: ship the highest-CR treatment if any beats control by
both thresholds, else ship control.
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


class HardStop(ConvergenceRule):
    name = "hard_stop"

    def __init__(
        self,
        *,
        stop_day: int = 30,
        optimizing_metric: str = "conversion_rate",
        sufficing_metric: str = "prepaid",
        optimizing_threshold: float = 0.01,
        sufficing_threshold: float = 0.015,
    ) -> None:
        self.stop_day = stop_day
        self.optimizing_metric = optimizing_metric
        self.sufficing_metric = sufficing_metric
        self.optimizing_threshold = optimizing_threshold
        self.sufficing_threshold = sufficing_threshold

    def config(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "stop_day": self.stop_day,
            "optimizing_threshold": self.optimizing_threshold,
            "sufficing_threshold": self.sufficing_threshold,
        }

    def apply(
        self,
        state: Dict[str, Any],
        day: int,
        archetype: Archetype,
    ) -> List[Dict[str, Any]]:
        if day < self.stop_day:
            return []

        action_names = state["action_names"]
        converged = state["converged_signals"]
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
                extra_history_fields={"trigger_day": day, "stop_day": self.stop_day},
            )
            audit.append(entry)

        if audit:
            update_experiment_status(state)
        return audit
