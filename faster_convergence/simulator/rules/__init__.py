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

class HardStop15d(HardStop):
    """HardStop variant that fires at day 15 instead of day 30.

    Kept as a distinct class so it gets a separate name attribute and
    distinct run-dir + dashboard column. Used to test how much of
    `hard_stop`'s apparent CR lift is driven by noisy early cum-data.
    """
    name = "hard_stop_15d"


class HardStop7d(HardStop):
    """HardStop variant that fires at day 7."""
    name = "hard_stop_7d"


class HardStop3d(HardStop):
    """HardStop variant that fires at day 3."""
    name = "hard_stop_3d"


RULE_REGISTRY = {
    "hard_stop": HardStop,
    "hard_stop_15d": HardStop15d,
    "hard_stop_7d": HardStop7d,
    "hard_stop_3d": HardStop3d,
    "traffic_convergence": TrafficConvergenceStop,
    "long_tail_projection": LongTailProjection,
}

__all__ = [
    "ConvergenceRule",
    "force_terminate_cell",
    "HardStop",
    "HardStop15d",
    "HardStop7d",
    "HardStop3d",
    "TrafficConvergenceStop",
    "LongTailProjection",
    "RULE_REGISTRY",
]
