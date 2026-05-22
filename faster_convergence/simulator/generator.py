"""Transitional submodule shim. Re-exports from archetype_lab.generator.
Removed in Phase 3 with the rest of simulator/.
"""
from archetype_lab.generator import (  # noqa: F401
    sample_daily_volumes,
    sample_cell_counts,
    allocate_actions,
    sample_outcomes,
    extract_eliminated_and_best,
    SimulatorGenerator,
)
