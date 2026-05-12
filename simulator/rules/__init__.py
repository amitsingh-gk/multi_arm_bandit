"""Phase 2 convergence rules. Each rule wraps V1 — never modifies it.

A rule is applied AFTER V1's `update_arm` each day. It can:
  - Force-terminate any in-progress signal group via `force_terminate_cell`.
  - Inspect cumulative grid state, converged_signals, archetype.

Rules are deliberately stateless across runs (one rule instance per run).
"""

from .base import ConvergenceRule, force_terminate_cell
from .hard_stop import HardStop
from .traffic_convergence import TrafficConvergenceStop
from .long_tail_projection import LongTailProjection

RULE_REGISTRY = {
    "hard_stop": HardStop,
    "traffic_convergence": TrafficConvergenceStop,
    "long_tail_projection": LongTailProjection,
}

__all__ = [
    "ConvergenceRule",
    "force_terminate_cell",
    "HardStop",
    "TrafficConvergenceStop",
    "LongTailProjection",
    "RULE_REGISTRY",
]
