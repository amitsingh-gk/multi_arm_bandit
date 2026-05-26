"""Cross-merchant dashboard — one page that compares every onboarded merchant.

Auto-discovers merchants under `runs/<m>/` (anything with a `base/baseline/*/comparison_to_prod.csv`
counts as onboarded). Reads the same per-merchant artefacts that the individual dashboards read,
aggregates into four tables, and writes a self-contained HTML page.

Output:
  runs/_cross/dashboard.html                                  — stable path
  runs/_cross/dashboards/<date>_run_<NN>/dashboard.html       — timestamped archive
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config  # noqa: E402
from shared.paths import next_run_name  # noqa: E402
from viz._chart_utils import figure_to_html_chunk, headline_block, wrap_html  # noqa: E402
from viz._rank_utils import (  # noqa: E402
    OVERLAP_MAX_PCT,
    OVERLAP_MIN_PCT,
    RULE_NAMES as _RANK_RULE_NAMES,
    STRATEGIES_WITH_BASELINE,
    V1_BASELINE,
    mean_rank_across,
    per_merchant_size_ranks,
    projected_delta_col,
    shippable_gates,
)

import plotly.graph_objects as go  # noqa: E402


def _latest(pattern: str) -> Optional[Path]:
    paths = sorted(glob.glob(pattern))
    return Path(paths[-1]) if paths else None


def _discover_merchants() -> List[str]:
    """Lowercase merchant directory names that have a baseline comparison_to_prod on disk."""
    out = []
    for child in sorted((REPO / "runs").iterdir()):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        if _latest(str(child / "base/baseline/*/comparison_to_prod.csv")) is not None:
            out.append(child.name)
    return out


def _load_merchant(m: str) -> Dict[str, object]:
    """Pull every per-merchant artefact this dashboard needs."""
    arch_path = REPO / f"archetype_lab/archetypes/{m}/base.json"
    arch = json.loads(arch_path.read_text()) if arch_path.exists() else {}
    sat = arch.get("signal_action_truth", {})
    observed_cells = len({tuple(k.split("|")[:3]) for k in sat.keys()}) if sat else 0
    observed_pairs = sum(1 for v in sat.values() if v.get("historical_weight", 0) > 0)
    # Per-merchant optimising metric drives which column the ranking reads. Default
    # to "conversion_rate" if the config can't be loaded (matches current onboarded set).
    try:
        cfg = load_merchant_config(m, REPO)
        optimizing_metric = cfg.v1.optimizing_metric
        sufficing_metric = cfg.v1.sufficing_metric
        sufficing_threshold = cfg.v1.sufficing_threshold
    except Exception:
        optimizing_metric = "conversion_rate"
        sufficing_metric = "prepaid"
        sufficing_threshold = 0.015

    # baseline comparison
    comp_csv = _latest(str(REPO / f"runs/{m}/base/baseline/*/comparison_to_prod.csv"))
    overall: Dict[str, Tuple[float, float, float, bool]] = {}
    per_pair_n = per_pair_within = 0
    dp_both = dp_match = 0
    if comp_csv is not None:
        df = pd.read_csv(comp_csv)
        for _, r in df[df["table"] == "overall"].iterrows():
            overall[r["metric"]] = (r["prod"], r["sim"], r["delta"], bool(r["pass"]))
        pcas = df[df["table"] == "per_cell_arm_summary"]
        if not pcas.empty:
            per_pair_n = int(pcas[pcas["metric"] == "n_pairs"]["value"].values[0])
            per_pair_within = int(pcas[pcas["metric"] == "pairs_within_2pp"]["value"].values[0])
        dp = df[df["table"] == "decision_parity"]
        both = dp[dp["prod_converged"].notna() & dp["sim_converged"].notna()]
        dp_both = len(both)
        if dp_both:
            dp_match = int(both["winner_match"].apply(lambda x: x is True or x == "True").sum())

    # convergence agreement (per variant: count of cells where all strategies match ground truth)
    # plus per-rule overlap with V1 baseline (cells where rule winner == baseline winner, both decided)
    agreement: Dict[str, Tuple[int, int, int]] = {}  # size -> (min, max, n_cells)
    v1_overlap: Dict[str, Dict[str, Tuple[int, int]]] = {}  # size -> rule -> (match, n_both_decided)
    for size in ("native", "small", "large"):
        if size == "native":
            cs = _latest(str(REPO / f"runs/{m}/variants/_summary/*/convergence_similarity.csv"))
        else:
            cs = _latest(str(REPO / f"runs/{m}/sizes/{size}/variants/_summary/*/convergence_similarity.csv"))
        if cs is None:
            continue
        d = pd.read_csv(cs)
        per_var = d.groupby("variant")["full_agreement"].apply(lambda s: int(s.sum()))
        n_cells = len(d) // d["variant"].nunique()
        agreement[size] = (int(per_var.min()), int(per_var.max()), int(n_cells))
        # Per-rule overlap with V1 baseline.
        per_rule_overlap: Dict[str, Tuple[int, int]] = {}
        for rule_name in RULE_NAMES:
            if rule_name not in d.columns:
                continue
            mask = (d["baseline"] != "in_progress") & (d[rule_name] != "in_progress")
            both = d[mask]
            n_both = len(both)
            n_match = int((both[rule_name] == both["baseline"]).sum()) if n_both else 0
            per_rule_overlap[rule_name] = (n_match, n_both)
        v1_overlap[size] = per_rule_overlap

    # best ΔCR rule per size + per-rule aggregates (mean across 6 variants) per size
    best_rule: Dict[str, Tuple[str, str, float]] = {}
    rule_aggs: Dict[str, Dict[str, Dict[str, float]]] = {}  # size -> rule -> {projected, days, overlap_*}
    for size in ("native", "small", "large"):
        if size == "native":
            no = _latest(str(REPO / f"runs/{m}/variants/_summary/*/net_outcome.csv"))
        else:
            no = _latest(str(REPO / f"runs/{m}/sizes/{size}/variants/_summary/*/net_outcome.csv"))
        if no is None:
            continue
        d = pd.read_csv(no)
        proj_col = projected_delta_col(optimizing_metric)
        suf_col = projected_delta_col(sufficing_metric)
        if proj_col not in d.columns:
            continue
        rules = d[d["strategy"] != "baseline"].dropna(subset=[proj_col])
        if rules.empty:
            continue
        top = rules.sort_values(proj_col, ascending=False).iloc[0]
        best_rule[size] = (str(top["strategy"]), str(top["variant"]), float(top[proj_col]))
        # Per-rule mean across the 6 variants for this (merchant, size).
        # days_to_term: use termination_day where present, else days_run (matches dashboard.py:_termination_series).
        guard_pp = sufficing_threshold * 100.0
        per_rule = {}
        for rule_name, sub in rules.groupby("strategy"):
            days = sub["termination_day"].fillna(sub["days_run"]).astype(float)
            overlap = v1_overlap.get(size, {}).get(rule_name)
            opt_pp = float(sub[proj_col].mean())
            sufficing_pp = (
                float(sub[suf_col].mean()) if suf_col in sub.columns else float("nan")
            )
            sufficing_fail = (
                not pd.isna(sufficing_pp) and sufficing_pp < -guard_pp
            )
            rank_pp = min(opt_pp, 0.0) if sufficing_fail else opt_pp
            per_rule[rule_name] = {
                "projected": opt_pp,
                "sufficing_pp": sufficing_pp,
                "sufficing_fail": sufficing_fail,
                "rank_pp": rank_pp,
                "days": float(days.mean()),
                "overlap_match": overlap[0] if overlap else 0,
                "overlap_n": overlap[1] if overlap else 0,
                "n_variants_fired": int((sub[proj_col].abs() > 1e-9).sum()),
                "n_variants": int(len(sub)),
            }
        rule_aggs[size] = per_rule

    return {
        "merchant": m,
        "display_name": arch.get("merchant_name", m),
        "merchant_id": arch.get("merchant_id"),
        "mu": arch.get("daily_total_requests", {}).get("mean"),
        "sigma": arch.get("daily_total_requests", {}).get("std"),
        "empirical_days": len(arch.get("provenance", {}).get("empirical_daily_total", [])),
        "observed_cells": observed_cells,
        "observed_pairs": observed_pairs,
        "n_pairs": len(sat),
        "v1_config": arch.get("flag_meanings", {}),
        "optimizing_metric": optimizing_metric,
        "sufficing_metric": sufficing_metric,
        "sufficing_threshold": sufficing_threshold,
        "overall": overall,
        "per_pair_n": per_pair_n,
        "per_pair_within": per_pair_within,
        "dp_both": dp_both,
        "dp_match": dp_match,
        "agreement": agreement,
        "best_rule": best_rule,
        "rule_aggs": rule_aggs,
        "has_dashboard": (REPO / f"runs/{m}/dashboard.html").exists(),
    }


def _table_html(headers: List[str], rows: List[List[str]], cls: str = "cross-tbl") -> str:
    th = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'


def _fmt_pp(v: Optional[float]) -> str:
    return "—" if v is None else f"{v*100:+.2f}pp"


def _fmt_int(v: Optional[float]) -> str:
    return "—" if v is None else f"{int(v):,}"


def _fundamentals_table(data: List[Dict[str, object]]) -> str:
    headers = ["Merchant", "id", "Native μ", "σ", "CV", "Empirical days", "Observed cells", "Observed pairs"]
    rows = []
    for d in data:
        mu = d["mu"]; sigma = d["sigma"]
        cv = (sigma / mu) if (mu and sigma) else None
        rows.append([
            f'<a href="../{d["merchant"]}/dashboard.html">{d["display_name"]}</a>',
            str(d["merchant_id"] or "—"),
            f"{mu:,.0f}" if mu else "—",
            f"{sigma:,.0f}" if sigma else "—",
            f"{cv:.2f}" if cv is not None else "—",
            str(d["empirical_days"]),
            f"{d['observed_cells']}/27",
            f"{d['observed_pairs']}/{d['n_pairs']}",
        ])
    return _table_html(headers, rows)


def _fidelity_table(data: List[Dict[str, object]]) -> str:
    headers = ["Merchant", "Overall PASS", "Aggregate CR Δ", "Aggregate Prepaid Δ", "Control-share Δ",
               "Per-pair within ±2pp", "Conv. in both", "Winner match"]
    rows = []
    for d in data:
        o = d["overall"]
        # Count up to 6 standard metrics that exist
        metric_keys = ["total_requests", "total_orders", "total_prepaid_orders",
                       "aggregate_CR", "aggregate_Prepaid_rate", "control_traffic_share"]
        present = [k for k in metric_keys if k in o]
        n_pass = sum(1 for k in present if o[k][3])
        n_total = len(present)
        pass_html = (f'<span class="pos">{n_pass}/{n_total}</span>' if n_pass == n_total
                     else f'<span class="neg">{n_pass}/{n_total}</span>')
        cr_d = o.get("aggregate_CR", (None,) * 4)
        pr_d = o.get("aggregate_Prepaid_rate", (None,) * 4)
        ts_d = o.get("control_traffic_share", (None,) * 4)
        def fmt(t):
            if t == (None,) * 4: return "—"
            cls = "neg" if t[3] is False else ""
            return f'<span class="{cls}">{t[2]*100:+.2f}pp</span>'
        rows.append([
            d["display_name"], pass_html, fmt(cr_d), fmt(pr_d), fmt(ts_d),
            f"{d['per_pair_within']}/{d['per_pair_n']}" if d["per_pair_n"] else "—",
            f"{d['dp_both']}/27",
            f"{d['dp_match']}/{d['dp_both']}" if d["dp_both"] else "—",
        ])
    return _table_html(headers, rows)


def _agreement_table(data: List[Dict[str, object]]) -> str:
    headers = ["Merchant", "Cells", "Native (min–max)", "Small (min–max)", "Large (min–max)"]
    rows = []
    for d in data:
        ag = d["agreement"]
        def fmt(size):
            if size not in ag: return "—"
            mn, mx, n = ag[size]
            return f"{mn}–{mx}"
        cells = next((v[2] for v in ag.values()), "—")
        rows.append([d["display_name"], str(cells), fmt("native"), fmt("small"), fmt("large")])
    return _table_html(headers, rows)


def _best_rule_table(data: List[Dict[str, object]]) -> str:
    headers = ["Merchant", "Native", "Small", "Large"]
    rows = []
    for d in data:
        br = d["best_rule"]
        def fmt(size):
            if size not in br: return "—"
            rule, variant, dcr = br[size]
            cls = "pos" if dcr > 0 else ("neg" if dcr < 0 else "")
            return f'{rule} on {variant}: <span class="{cls}">{dcr:+.3f}pp</span>'
        rows.append([d["display_name"], fmt("native"), fmt("small"), fmt("large")])
    return _table_html(headers, rows)


RULE_NAMES = ["hard_stop", "hard_stop_15d", "hard_stop_7d", "hard_stop_3d",
              "traffic_convergence", "long_tail_projection"]

# Merchants excluded from cross-merchant rule-rank means. Rule rankings are
# within-merchant comparisons (rule vs V1-baseline on the SAME simulator), so
# sim-vs-prod divergence doesn't contaminate the rule comparison itself — it
# only means "if we deploy on real merchant, the lift might differ in magnitude."
# Keep merchants with weak fidelity in the mean; flag them in the caveat banner.
EXCLUDED_FROM_RULE_AVG: set = set()


def _per_merchant_strategy_ranks(d: Dict[str, object], size: str) -> Optional[Dict[str, float]]:
    """For one merchant × size, compute fractional ranks of all 7 strategies.

    Returns `{strategy: rank}` (rank 1 = best Day-91 ΔOpt for this merchant ×
    size — picked-arm steady-state delta on V1 baseline's grid; no exploration
    cost amortization). v1_baseline is auto-added at 0pp by per_merchant_size_ranks.
    Returns None if the merchant has no rule data for this size.

    Uses the `rank_pp` field pre-computed in `_load_merchant`, which applies
    V1's sufficing guardrail: rules whose mean Δ-sufficing breaches
    `sufficing_threshold × 100` pp are clamped to `min(projected, 0)` so they
    cannot rank above v1_baseline on a sufficing-violating CR win.
    """
    rule_agg = d["rule_aggs"].get(size, {})
    if not rule_agg:
        return None
    rank_by_strategy: Dict[str, float] = {}
    any_data = False
    for rule_name, agg in rule_agg.items():
        pp = agg.get("rank_pp", agg.get("projected"))
        if pp is None or pd.isna(pp):
            continue
        rank_by_strategy[rule_name] = float(pp)
        any_data = True
    if not any_data:
        return None
    return per_merchant_size_ranks(rank_by_strategy)


def _rule_aggregates_for_size(data: List[Dict[str, object]], size: str) -> pd.DataFrame:
    """Per-size strategy ranking aggregated across merchants by mean fractional rank.

    For each merchant, rank the 7 strategies (6 rules + v1_baseline at 0) by
    that merchant's own optimising-metric **Day-91 ΔOpt** — the rule's picked-arm
    steady-state minus V1's picked-arm steady-state, both traffic-weighted and
    evaluated on Day 91 when picks have stabilised. Then average the fractional
    ranks across merchants to produce the per-size headline.

    Why ranks not magnitudes: not all merchants use the same optimising metric,
    and even among CR-optimising merchants the absolute ΔCR scale varies with
    volume regime and fidelity. Ordinal ranks let every merchant contribute one
    equal-weight vote regardless of metric or magnitude. Merchants listed in
    EXCLUDED_FROM_RULE_AVG are skipped entirely.

    Returns a DataFrame with one row per strategy, columns:
        strategy, avg_rank, n_merchants, median_own_metric_pp,
        median_cr_pp, median_prepaid_pp, mean_days, overlap_pct,
        overlap_match, overlap_n, note
    Sorted by `avg_rank` ascending (best first).
    """
    # Per-merchant ranks for this size; build the contributing-merchants set first so
    # supplementary stats (n_merchants, median, etc.) only count merchants whose ranks
    # actually fed into the aggregation. Otherwise v1_baseline's n_merchants drifts
    # higher than the other strategies' for sparse-data sizes.
    per_merchant_ranks: List[Dict[str, float]] = []
    contributing_merchants: set = set()
    for d in data:
        if d["merchant"] in EXCLUDED_FROM_RULE_AVG:
            continue
        r = _per_merchant_strategy_ranks(d, size)
        if r is not None:
            per_merchant_ranks.append(r)
            contributing_merchants.add(d["merchant"])
    if not per_merchant_ranks:
        return pd.DataFrame()
    avg_rank = mean_rank_across(per_merchant_ranks)
    # Per-strategy supplementary stats across merchants (informational).
    # Two views of lift:
    #   - `median_own_metric_pp`: the gate input. Pools every merchant's lift in
    #     its OWN optimising metric (pp units differ across merchants, but the
    #     sign of the median is metric-agnostic — equal-weight per merchant).
    #   - `median_cr_pp` / `median_prepaid_pp`: split by metric for context. NOT
    #     used in the gate; their unit-incoherence problem (pp of CR vs pp of
    #     Prepaid) made them dangerous as a single-number summary, but per-metric
    #     they're informative about which cohort is driving lift.
    rows = []
    for strategy in STRATEGIES_WITH_BASELINE:
        if strategy not in avg_rank:
            continue
        own_metric_lifts: List[float] = []
        projected_by_metric: Dict[str, List[float]] = {"conversion_rate": [], "prepaid": []}
        days_vals: List[float] = []
        overlap_match_total = 0
        overlap_n_total = 0
        never_fired_merchants: List[str] = []
        n_merchants_with_data = 0
        for d in data:
            if d["merchant"] not in contributing_merchants:
                continue
            metric = str(d.get("optimizing_metric", "conversion_rate"))
            bucket = projected_by_metric.setdefault(metric, [])
            rule_agg = d["rule_aggs"].get(size, {})
            if strategy == V1_BASELINE:
                bucket.append(0.0)
                own_metric_lifts.append(0.0)
                n_merchants_with_data += 1
                continue
            agg = rule_agg.get(strategy)
            if agg is None:
                continue
            n_merchants_with_data += 1
            # Use sufficing-clamped rank_pp so a CR win that breaches V1's prepaid
            # guardrail can't inflate the median lift — matches the per-merchant
            # dashboard's clamp.
            lift = agg.get("rank_pp", agg.get("projected"))
            if not pd.isna(lift):
                bucket.append(lift)
                own_metric_lifts.append(lift)
            days_vals.append(agg["days"])
            overlap_match_total += agg.get("overlap_match", 0)
            overlap_n_total += agg.get("overlap_n", 0)
            if agg["n_variants_fired"] == 0:
                never_fired_merchants.append(d["display_name"])
        if n_merchants_with_data == 0:
            continue

        def _median(vals: List[float]) -> float:
            return float(pd.Series(vals).median()) if vals else float("nan")

        mean_days = float(pd.Series(days_vals).mean()) if days_vals else float("nan")
        overlap_pct = (overlap_match_total / overlap_n_total * 100.0) if overlap_n_total else float("nan")
        n_positive_lift = sum(1 for x in own_metric_lifts if x > 0)
        note_parts: List[str] = []
        if never_fired_merchants:
            note_parts.append(
                f"never fires for {len(never_fired_merchants)}/{n_merchants_with_data} merchants "
                f"({', '.join(never_fired_merchants)})"
            )
        rows.append({
            "strategy": strategy,
            "avg_rank": avg_rank[strategy],
            "n_merchants": n_merchants_with_data,
            "median_own_metric_pp": _median(own_metric_lifts),
            "n_positive_lift": n_positive_lift,
            "n_with_lift_data": len(own_metric_lifts),
            "median_cr_pp": _median(projected_by_metric.get("conversion_rate", [])),
            "n_cr": len(projected_by_metric.get("conversion_rate", [])),
            "median_prepaid_pp": _median(projected_by_metric.get("prepaid", [])),
            "n_prepaid": len(projected_by_metric.get("prepaid", [])),
            "mean_days": mean_days,
            "overlap_pct": overlap_pct,
            "overlap_match": overlap_match_total,
            "overlap_n": overlap_n_total,
            "note": "; ".join(note_parts),
        })
    df = pd.DataFrame(rows)
    return df.sort_values("avg_rank", ascending=True, na_position="last").reset_index(drop=True)


def _rule_rank_matrix_html(data: List[Dict[str, object]]) -> str:
    """7-strategy × 3-size matrix: avg fractional rank across merchants per size + mean.

    The 7th strategy is `v1_baseline` (V1's own convergence, Day-91 ΔOpt = 0pp
    by construction). Anything ranked below v1_baseline at the size-aggregate
    level picked worse arms than baseline across the cohort and would be
    shipping a worse Day-91 metric on average. The "Mean avg rank" column
    averages the per-size avg-ranks and is the headline cross-size measure.
    """
    per_size_df = {sz: _rule_aggregates_for_size(data, sz) for sz in ("native", "small", "large")}
    # Build {strategy: {size: avg_rank}} from the per-size DataFrames.
    strat_view: Dict[str, Dict[str, float]] = {}
    for sz, df in per_size_df.items():
        if df.empty:
            continue
        for _, row in df.iterrows():
            strat_view.setdefault(str(row["strategy"]), {})[sz] = float(row["avg_rank"])

    # Mean-of-means across sizes (only sizes where the strategy has data count).
    def mean_of_means(strat: str) -> float:
        vals = list(strat_view.get(strat, {}).values())
        return sum(vals) / len(vals) if vals else float("inf")

    pref_index = {s: i for i, s in enumerate(STRATEGIES_WITH_BASELINE)}
    ordered = sorted(
        strat_view.keys(),
        key=lambda s: (mean_of_means(s), pref_index.get(s, 999)),
    )

    def fmt_rank(v: Optional[float]) -> str:
        if v is None or pd.isna(v):
            return "—"
        return f"{v:.2f}"

    def strat_label(strat: str) -> str:
        if strat == V1_BASELINE:
            return "<strong>v1_baseline (no rule)</strong>"
        return strat

    headers = ["Strategy", "Native (avg rank)", "Small (avg rank)", "Large (avg rank)", "Mean avg rank"]
    rows = []
    for strat in ordered:
        row_view = strat_view.get(strat, {})
        cells = [
            strat_label(strat),
            fmt_rank(row_view.get("native")),
            fmt_rank(row_view.get("small")),
            fmt_rank(row_view.get("large")),
            f"<strong>{mean_of_means(strat):.2f}</strong>" if mean_of_means(strat) != float("inf") else "—",
        ]
        rows.append(cells)
    # Mark the v1_baseline row by adding a CSS class via a special table builder.
    return _baseline_aware_table_html(headers, rows, ordered)


def _baseline_aware_table_html(headers: List[str], rows: List[List[str]], strategies_in_order: List[str]) -> str:
    th = "".join(f"<th>{h}</th>" for h in headers)
    body_parts: List[str] = []
    for strat, cells in zip(strategies_in_order, rows):
        row_cls = ' class="v1-baseline-row"' if strat == V1_BASELINE else ""
        body_parts.append(
            f"<tr{row_cls}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        )
    return (
        f'<table class="cross-tbl"><thead><tr>{th}</tr></thead>'
        f'<tbody>{"".join(body_parts)}</tbody></table>'
    )


def _rule_rank_table_html(df: pd.DataFrame, size_label: str) -> str:
    """Per-size strategy ranking aggregated across merchants.

    Columns: rank position, strategy, avg fractional rank, median Day-91 ΔCR
    (across CR-optimising merchants), median Day-91 ΔPrepaid (across
    prepaid-optimising merchants), mean days-to-terminate, overlap with V1,
    SHIP/DROP from the 2-gate selector, note. Medians are split by metric
    because pp of CR and pp of Prepaid are not unit-homogeneous.
    """
    def fmt_pp(v):
        if pd.isna(v): return "—"
        cls = "pos" if v > 0 else ("neg" if v < 0 else "")
        return f'<span class="{cls}">{v:+.3f}pp</span>'
    def fmt_overlap(pct, match, n):
        if pd.isna(pct) or not n:
            return "—"
        return f"{pct:.1f}% ({int(match)}/{int(n)})"
    def fmt_days(v):
        if pd.isna(v):
            return "—"
        return f"{v:.0f}d"

    # Header subscripts use the per-strategy n_cr / n_prepaid from the first row
    # — these are consistent across strategies for a given size (every strategy is
    # evaluated against the same set of contributing merchants).
    n_cr = int(df["n_cr"].iloc[0]) if not df.empty else 0
    n_prep = int(df["n_prepaid"].iloc[0]) if not df.empty else 0

    n_with_lift = int(df["n_with_lift_data"].iloc[0]) if not df.empty else 0
    headers = [
        "#", "Strategy", "Avg rank",
        f"Median own-metric lift (n={n_with_lift})",
        "Positive lift / n",
        f"Median ΔCR (n={n_cr})",
        f"Median ΔPrepaid (n={n_prep})",
        "Mean days to term", "Overlap with V1", "Shippable?", "Note",
    ]
    body_parts: List[str] = []
    for i, r in df.iterrows():
        strat = str(r["strategy"])
        is_baseline = strat == V1_BASELINE
        row_cls = ' class="v1-baseline-row"' if is_baseline else ""
        label = "<strong>v1_baseline (no rule)</strong>" if is_baseline else strat
        days_cell = "—" if is_baseline else fmt_days(r.get("mean_days", float("nan")))
        overlap_cell = (
            "— (V1 itself)" if is_baseline
            else fmt_overlap(r.get("overlap_pct", float("nan")),
                             r.get("overlap_match", 0),
                             r.get("overlap_n", 0))
        )
        if is_baseline:
            ship_cell = '<span class="ship-ref">— (reference)</span>'
        else:
            passes, reason = shippable_gates(
                median_own_metric_pp=r.get("median_own_metric_pp"),
                overlap_pct=r.get("overlap_pct"),
                overlap_n=int(r.get("overlap_n", 0)),
            )
            if passes:
                ship_cell = '<span class="ship-yes">SHIP</span>'
            else:
                ship_cell = f'<span class="ship-no">DROP</span> <span class="ship-reason">{reason}</span>'
        cells = [
            str(i + 1),
            label,
            f"<strong>{r['avg_rank']:.2f}</strong>",
            fmt_pp(r["median_own_metric_pp"]),
            f"{int(r['n_positive_lift'])}/{int(r['n_with_lift_data'])}",
            fmt_pp(r["median_cr_pp"]),
            fmt_pp(r["median_prepaid_pp"]),
            days_cell,
            overlap_cell,
            ship_cell,
            r["note"] or "—",
        ]
        body_parts.append(f"<tr{row_cls}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    th = "".join(f"<th>{h}</th>" for h in headers)
    return (
        f'<table class="cross-tbl"><thead><tr>{th}</tr></thead>'
        f'<tbody>{"".join(body_parts)}</tbody></table>'
    )


def _fidelity_sidebar_html(data: List[Dict[str, object]]) -> str:
    """One-line per-merchant fidelity stamp, used as a caveat above the rank tables."""
    stamps = []
    flagged = []
    for d in data:
        o = d["overall"]
        metric_keys = ["total_requests", "total_orders", "total_prepaid_orders",
                       "aggregate_CR", "aggregate_Prepaid_rate", "control_traffic_share"]
        present = [k for k in metric_keys if k in o]
        n_pass = sum(1 for k in present if o[k][3])
        n_total = len(present)
        glyph = "" if n_pass == n_total else " ⚠"
        stamps.append(f'{d["display_name"]}: {n_pass}/{n_total}{glyph}')
        if n_pass != n_total:
            flagged.append(d["display_name"])
    body = " · ".join(stamps)
    extra = ""
    if flagged:
        extra = (
            f"<br><em>{', '.join(flagged)} contributed to the means even though sim-vs-prod fidelity is weak. "
            f"That's intentional: rule rankings are within-merchant comparisons (rule vs V1 on the same simulator), "
            f"so absolute-CR fidelity doesn't break the comparison — only the deployed-magnitude estimate.</em>"
        )
    return (
        '<p class="caption" style="background:#fff8e1;border:1px solid #ffe0a3;padding:8px 12px;border-radius:4px">'
        f'<strong>Reader caveat — sim-vs-prod overall PASS per merchant:</strong><br>{body}{extra}</p>'
    )


def _mu_cv_scatter(data: List[Dict[str, object]]) -> go.Figure:
    """Native μ vs CV scatter — one dot per merchant. Labels each merchant."""
    xs = [d["mu"] for d in data if d["mu"]]
    ys = [(d["sigma"] / d["mu"]) for d in data if d["mu"] and d["sigma"]]
    labels = [d["display_name"] for d in data if d["mu"] and d["sigma"]]
    fig = go.Figure(go.Scatter(
        x=xs, y=ys, mode="markers+text", text=labels, textposition="top center",
        marker=dict(size=14, color="#1f77b4"),
        hovertemplate="%{text}<br>μ=%{x:.0f} req/day<br>CV=%{y:.2f}<extra></extra>",
    ))
    # Reference lines for tier targets
    for x, label in [(1000, "small"), (6500, "medium"), (10000, "large")]:
        fig.add_vline(x=x, line_dash="dot", line_color="#aaa",
                      annotation_text=label, annotation_position="top")
    fig.update_layout(
        title="Merchant volume landscape — native μ vs CV (high CV ⇒ noisy demand, harder to fit)",
        xaxis=dict(title="native μ (req/day, log)", type="log"),
        yaxis_title="CV (σ / μ)",
        height=380,
        margin=dict(l=60, r=20, t=60, b=50),
    )
    return fig


CROSS_CSS = """
table.cross-tbl { border-collapse: collapse; margin: 12px 0 24px; font-size: 14px; }
table.cross-tbl th, table.cross-tbl td { border: 1px solid #d0d7de; padding: 6px 12px; text-align: left; }
table.cross-tbl th { background: #f4f6f8; font-weight: 600; }
table.cross-tbl tr:nth-child(even) td { background: #fafbfc; }
table.cross-tbl tr.v1-baseline-row td { background: #fff8e1 !important; border-top: 2px solid #b8860b; border-bottom: 2px solid #b8860b; }
.pos { color: #1a7f37; font-weight: 600; }
.neg { color: #cf222e; font-weight: 600; }
.ship-yes { background: #d4edda; color: #155724; padding: 1px 8px; border-radius: 3px; font-weight: 600; }
.ship-no { background: #f8d7da; color: #721c24; padding: 1px 8px; border-radius: 3px; font-weight: 600; }
.ship-reason { color: #888; font-size: 11.5px; margin-left: 4px; }
.ship-ref { color: #888; font-size: 12.5px; }
p.caption { color: #666; font-size: 13px; margin: 4px 0 12px; }
"""


def render_cross_dashboard() -> Tuple[Path, Path]:
    merchants = _discover_merchants()
    if not merchants:
        raise SystemExit("no merchants found under runs/<m>/base/baseline/")
    data = [_load_merchant(m) for m in merchants]
    # Sort by native μ ascending so the table reads small→large
    data.sort(key=lambda d: d["mu"] or 0)

    page_title = f"Cross-merchant dashboard — {len(data)} merchants"
    total_runs = sum(len(list((REPO / f"runs/{d['merchant']}/variants").rglob("meta.json"))) for d in data)
    headline = headline_block([
        ("merchants", str(len(data)), ""),
        ("variant runs on disk", f"{total_runs:,}", ""),
        ("native μ range", f"{min(d['mu'] for d in data if d['mu']):,.0f} – {max(d['mu'] for d in data if d['mu']):,.0f}", ""),
        ("CV range", f"{min((d['sigma']/d['mu']) for d in data if d['mu']):,.2f} – {max((d['sigma']/d['mu']) for d in data if d['mu']):,.2f}", ""),
    ])

    sections = [
        ("Merchants — fundamentals",
         "<p class='caption'>One row per onboarded merchant. CV (σ/μ) flags how peaky volume is — high CV ⇒ frequent zero-volume days the runner now no-ops.</p>"
         + _fundamentals_table(data)),
        ("Volume landscape",
         "<p class='caption'>Where each merchant sits relative to the size tiers. A merchant near the small/medium/large dashed line gets a roughly 1× factor for that --size; far away ⇒ aggressive up/downscale.</p>"
         + figure_to_html_chunk(_mu_cv_scatter(data))),
        ("Sim-vs-prod fidelity (baseline @ native)",
         "<p class='caption'>Overall = pass count across the 6 sim-vs-prod aggregate metrics. Red Δ = metric fails its tolerance. Decision parity counts cells that converged on BOTH sides; winner match is among those.</p>"
         + _fidelity_table(data)),
        ("Convergence agreement (rule vs ground truth)",
         "<p class='caption'>Strict full-agreement: per variant, count of cells where ALL 7 strategies decided AND every strategy's chosen winner matches the variant's ground-truth winner. Range shown across the 6 variants. Larger size ⇒ more cells reach the convergence gate within 90 days ⇒ higher agreement.</p>"
         + _agreement_table(data)),
        ("Best ΔCR_pp rule per merchant × size",
         "<p class='caption'>Best (rule, variant) by <strong>Day-91 ΔCR_pp</strong> vs the variant's V1 baseline — i.e., the picked-arm steady-state CR delta evaluated on Day 91. Different merchants favor different rules — long-tail-shaped traffic suits long_tail_projection; flat or high-K merchants suit hard_stop variants.</p>"
         + _best_rule_table(data)),
    ]
    # Strategy × size rank matrix: avg fractional rank across merchants per size + mean.
    metrics_in_use = sorted({str(d.get("optimizing_metric", "conversion_rate")) for d in data})
    metric_blurb = (
        f"Mixed: {', '.join(metrics_in_use)}." if len(metrics_in_use) > 1
        else f"All merchants optimise <code>{metrics_in_use[0]}</code>."
    )
    sections.append((
        "Strategy rank by size (avg across merchants)",
        "<p class='caption'>Each strategy's <strong>mean fractional rank</strong> across merchants at each size. "
        "Per (merchant × size), the 7 strategies (6 rules + <code>v1_baseline</code>) are ranked 1–7 by that "
        "merchant's own <strong>Day-91 ΔOpt</strong> — the rule's picked-arm steady-state minus V1's "
        "picked-arm steady-state, both traffic-weighted by the merchant's cell PMF and evaluated on Day 91 "
        "when each side's picks have stabilised on traffic. Baseline has 90 days of maturity behind its "
        "picks; a fast rule has fewer — so a rule that picks the same arm as baseline ties at 0pp, and a "
        "rule that picks worse arms scores negative. Ranks are then averaged across merchants. "
        "Rank-aggregation is metric-agnostic — a merchant that optimises Prepaid contributes the same "
        f"kind of ordinal vote as a CR-optimising merchant. {metric_blurb} "
        "The <code>v1_baseline</code> row is the cutline: anything with mean avg rank worse than "
        "v1_baseline picked worse arms than baseline did and would be shipping a Day-91 metric below "
        "baseline's. <em>Speed advantage (the other axis of value) is shown in the per-merchant "
        "dashboards via mean termination day.</em></p>"
        + _rule_rank_matrix_html(data)
    ))
    # Per-size detail tables: avg-rank ranking + secondary stats. Median projected ΔOpt is
    # informational only — magnitudes ARE NOT cross-merchant comparable when merchants optimise
    # different metrics.
    rank_intro = (
        "<p class='caption'>For each size, rank the 7 strategies by <strong>mean fractional rank</strong> "
        "across merchants. Per (merchant × size), each merchant ranks the 7 strategies 1–7 by its own "
        "<strong>Day-91 ΔOpt</strong> (rule's picked-arm steady-state minus V1's picked-arm steady-state, "
        "both traffic-weighted and evaluated on Day 91 when picks have stabilised). Fractional ties get "
        "the average ordinal (1, 2.5, 2.5, 4 …). <strong>Median own-metric lift</strong> is the gate input: "
        "every merchant contributes one value — its lift in <em>its own</em> optimising metric (Prepaid "
        "for Portronics; CR for the others) — and the median is taken across all 4 merchants. The pp "
        "units differ but the SIGN of the median is metric-agnostic, and each merchant carries 1/n "
        "weight so a single merchant cannot dominate the gate. <strong>Positive lift / n</strong> shows "
        "how many merchants saw positive own-metric lift, for context. <strong>Median ΔCR / ΔPrepaid</strong> "
        "are the per-cohort medians (informational only — not used in the gate). "
        "<strong>Overlap with V1</strong> = fraction of (variant × cell) pairs where the rule shipped the "
        "same winner as V1-alone (among cells decided by both). "
        "<strong>Shippable?</strong> is a 2-gate decision rule: <em>(1)</em> median own-metric lift > 0pp, "
        f"and <em>(2)</em> overlap with V1 in [{OVERLAP_MIN_PCT:.0f}%, {OVERLAP_MAX_PCT:.0f}%] "
        "(not a rubberstamp, not noise). A strategy fails at the first miss; the reason is shown.</p>"
        + _fidelity_sidebar_html(data)
    )
    for size in ("native", "small", "large"):
        df = _rule_aggregates_for_size(data, size)
        if df.empty:
            body = f"<p class='caption'><em>No rule data on disk for {size} size.</em></p>"
        else:
            body = (rank_intro if size == "native" else "") + _rule_rank_table_html(df, size)
        sections.append((f"Strategy ranking — {size} size", body))

    footer = (
        '<hr style="margin-top:30px"><p style="color:#666;font-size:13px">'
        'Per-merchant dashboards: '
        + " · ".join(f'<a href="../{d["merchant"]}/dashboard.html">{d["display_name"]}</a>' for d in data if d["has_dashboard"])
        + '</p>'
    )

    html = wrap_html(sections, page_title, headline_html=headline, footer_html=footer)
    # Inject extra CSS for the table styles used above.
    html = html.replace("</head>", f"<style>{CROSS_CSS}</style></head>", 1)

    stable_path = REPO / "runs" / "_cross" / "dashboard.html"
    stable_path.parent.mkdir(parents=True, exist_ok=True)
    archive_root = REPO / "runs" / "_cross" / "dashboards"
    archive_root.mkdir(parents=True, exist_ok=True)
    archive_dir = archive_root / next_run_name(archive_root)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / "dashboard.html"

    stable_path.write_text(html)
    archive_path.write_text(html)
    return stable_path, archive_path
