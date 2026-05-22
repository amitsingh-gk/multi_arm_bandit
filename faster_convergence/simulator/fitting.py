"""Transitional submodule shim. Re-exports from archetype_lab.fitting.
Removed in Phase 3 with the rest of simulator/.
"""
from archetype_lab.fitting import (  # noqa: F401
    overlap_dates,
    fit_daily_totals,
    fit_funnel_rates,
    fit_joint_cell_pmf,
    fit_signal_action_truth,
    fit_merchant_wide_action_truth,
    fit_signal_marginals,
    fit_archetype,
)
