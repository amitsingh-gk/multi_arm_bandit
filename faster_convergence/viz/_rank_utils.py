"""Fractional rank aggregation across the 7 convergence strategies.

The 7 strategies are the 6 convergence rules + `v1_baseline` (no-rule, V1's own
convergence). v1_baseline's Day-91 ΔCR vs itself = 0pp by construction — it is
the reference, included so any rule whose Day-91 ΔCR is *below* zero ranks worse
than doing nothing.

**Ranking metric: Day-91 ΔCR_pp** (or ΔPrepaid_pp for Prepaid-optimising merchants).
This is the picked-arm steady-state delta — the daily CR the merchant would see
on Day 91, after each strategy's chosen winners have stabilised on traffic.
Baseline (V1) has 90 days of maturity behind its picks; a faster rule has fewer.
A fast rule that picks the same arm as baseline ties on Day-91 CR but wins on
speed; a fast rule that picks worse arms loses on Day-91 CR — and that loss is
what this ranking surfaces.

Ranking convention: higher Day-91 ΔCR → better → rank 1.
Tie-handling: fractional (pandas `method='average'`) — ties get the average of
their ordinal positions (1, 2.5, 2.5, 4), not competition ranks (1, 2, 2, 4).
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd


V1_BASELINE = "v1_baseline"

# How `MerchantConfig.v1.optimizing_metric` (lowercase, snake_case) maps to the
# column-naming convention used inside `net_outcome.csv` (CamelCase short name).
# Update this when adding a new optimising metric.
_METRIC_LABEL = {
    "conversion_rate": "CR",
    "prepaid": "Prepaid",
}


def metric_label(optimizing_metric: str) -> str:
    """Map the config's optimising-metric name to the CSV column label."""
    return _METRIC_LABEL.get(optimizing_metric, optimizing_metric)


def day91_delta_col(optimizing_metric: str) -> str:
    """net_outcome.csv column holding the Day-91 ΔPP for the optimising metric.

    Day-91 ΔPP = (rule's picked-arm steady-state metric) − (V1 baseline's picked-arm
    steady-state metric), traffic-weighted by `joint_cell_pmf`. By Day 91 each
    side's chosen winners have stabilised, so this is the daily-metric delta you
    would observe on Day 91 under each strategy's picks.
    """
    return f"Δ{metric_label(optimizing_metric)}_pp"


# Legacy alias — older callers (cross_merchant_dashboard) import this name.
# Same column, just framed as "Day-91" rather than "projected at convergence".
projected_delta_col = day91_delta_col

# Rule order matches scripts/net_outcome.py:STRATEGIES (minus "baseline" which
# is renamed to v1_baseline here). Used to fill in absent strategies as NaN so
# missing data is visible rather than silently dropped.
RULE_NAMES: Tuple[str, ...] = (
    "hard_stop",
    "hard_stop_15d",
    "hard_stop_7d",
    "hard_stop_3d",
    "traffic_convergence",
    "long_tail_projection",
)
STRATEGIES_WITH_BASELINE: Tuple[str, ...] = (V1_BASELINE,) + RULE_NAMES


def fractional_ranks(delta_by_strategy: Dict[str, float]) -> Dict[str, float]:
    """Rank strategies by Day-91 ΔPP, fractional ties.

    Input: `{strategy_name: delta_pp}` (Day-91 ΔCR_pp or ΔPrepaid_pp depending on
    optimising metric). Higher delta_pp ranks better (rank 1). Strategies with
    NaN delta are placed last with rank = max+1 of the non-NaN entries.

    Returns: `{strategy_name: rank}` where rank ∈ [1, n_strategies].
    """
    if not delta_by_strategy:
        return {}
    s = pd.Series(delta_by_strategy, dtype=float)
    # ascending=False so the highest delta_pp gets rank 1.
    # na_option='bottom' puts NaNs last in the ranking.
    ranked = s.rank(method="average", ascending=False, na_option="bottom")
    return {k: float(v) for k, v in ranked.items()}


def per_merchant_size_ranks(
    per_strategy_delta: Dict[str, float],
) -> Dict[str, float]:
    """Convenience wrapper: ensure v1_baseline (=0pp) is included before ranking.

    Pass in a `{rule_name: mean_day91_pp_across_variants}` for one (merchant, size).
    v1_baseline gets added at delta_pp=0 (the reference). Rules absent from the
    input stay absent — caller controls inclusion.
    """
    augmented = dict(per_strategy_delta)
    augmented.setdefault(V1_BASELINE, 0.0)
    return fractional_ranks(augmented)


def mean_rank_across(rank_dicts: Iterable[Dict[str, float]]) -> Dict[str, float]:
    """Mean rank per strategy across an iterable of rank dicts (one per merchant).

    Strategies absent from a given merchant's dict are skipped for that merchant
    (not counted as max rank) — the average is over merchants where the strategy
    actually had data.
    """
    sums: Dict[str, float] = {}
    counts: Dict[str, int] = {}
    for rd in rank_dicts:
        for strat, rank in rd.items():
            sums[strat] = sums.get(strat, 0.0) + rank
            counts[strat] = counts.get(strat, 0) + 1
    return {s: sums[s] / counts[s] for s in sums if counts[s] > 0}


def order_strategies(
    rank_by_strategy: Dict[str, float],
    preferred_order: Iterable[str] = STRATEGIES_WITH_BASELINE,
) -> List[str]:
    """Order strategies by ascending rank (best first); break ties by `preferred_order`."""
    pref_index = {s: i for i, s in enumerate(preferred_order)}

    def key(s: str) -> Tuple[float, int]:
        return (rank_by_strategy.get(s, float("inf")), pref_index.get(s, 999))

    return sorted(rank_by_strategy.keys(), key=key)


# --- Shippable gate ---------------------------------------------------------
# Two gates a convergence rule must pass to be considered shippable:
#   1. Lift in optimising metric > 0pp — for every cohort whose merchants
#      optimise a given metric, the strategy's median lift in that metric must
#      be positive. Phrased metric-agnostically: "lift in optimising metric > 0".
#   2. Overlap with V1 in a sweet spot — neither a V1 rubberstamp nor a
#      noise-maker.

OVERLAP_MIN_PCT = 60.0   # below this, rule is making too many different bets — risk
OVERLAP_MAX_PCT = 90.0   # above this, rule mostly rubberstamps V1 — no value
LIFT_TOLERANCE_PP = 0.0  # median lift must clear this in every represented metric


def shippable_gates(
    median_own_metric_pp: Optional[float],
    overlap_pct: Optional[float],
    overlap_n: int,
) -> Tuple[bool, str]:
    """Evaluate a strategy against the 2-gate shippable rule.

    Returns ``(passes, reason)``. ``reason`` is a neutral description of the
    first failing gate (or "PASS" when both hold).

    - Gate 1 (lift): median across merchants of their own-metric lift ≥ 0pp.
      Each merchant contributes one value — its lift in *its own* optimising
      metric (Prepaid for Portronics; CR for the others). pp units differ
      across merchants but the median's SIGN is meaningful: the typical
      merchant either sees positive lift or doesn't. Pooling gives each
      merchant equal weight (1/n) — a single merchant with a sign opposite
      the cohort majority can no longer dominate the gate.
    - Gate 2 (overlap): overlap_pct ∈ [OVERLAP_MIN_PCT, OVERLAP_MAX_PCT].
      Skipped when no overlap data exists (overlap_n == 0).
    """
    # Gate 1: pooled own-metric lift > 0.
    if median_own_metric_pp is not None and not pd.isna(median_own_metric_pp):
        if median_own_metric_pp < LIFT_TOLERANCE_PP:
            return False, f"lift in optimising metric < 0 (median {median_own_metric_pp:+.3f}pp)"

    # Gate 2: overlap window (skip if no data).
    if overlap_n > 0 and overlap_pct is not None and not pd.isna(overlap_pct):
        if overlap_pct < OVERLAP_MIN_PCT:
            return False, f"overlap too low ({overlap_pct:.1f}% < {OVERLAP_MIN_PCT:.0f}%)"
        if overlap_pct > OVERLAP_MAX_PCT:
            return False, f"overlap too high ({overlap_pct:.1f}% > {OVERLAP_MAX_PCT:.0f}%)"

    return True, "PASS"
