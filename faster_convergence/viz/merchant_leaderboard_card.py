"""Per-merchant cross-rule leaderboard HTML card.

Aggregates every (variant, rule) pair under runs/<m>/variants/ into a single
ranking of the rules themselves: which rule, *on average across this merchant's
variants*, gives the best speed × decision-quality tradeoff?

The aggregator is a new piece of logic (no upstream `aggregate_metrics` exists);
it composes the per-pair primitives in `scripts/compare_rule_to_baseline.py`
(`_terminal_state_from_final_grid`, `build_decision_parity`) and
`scripts/rule_performance.py` (`_aggregate`).
"""
from __future__ import annotations

import json
import re
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.compare_rule_to_baseline import (  # noqa: E402
    _terminal_state_from_final_grid,
    build_decision_parity,
)
from scripts.rule_performance import _aggregate  # noqa: E402
from shared.merchant_config import load_merchant_config  # noqa: E402
from viz._chart_utils import (  # noqa: E402
    figure_to_html_chunk,
    headline_block,
    scatter_tradeoff,
    wrap_html,
)

from shared.paths import RUN_NAME_PATTERN as TS_PATTERN  # noqa: E402

RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]


def _latest_ts(dir_: Path) -> Optional[Path]:
    if not dir_.exists():
        return None
    cands = sorted(p for p in dir_.iterdir() if p.is_dir() and TS_PATTERN.match(p.name))
    return cands[-1] if cands else None


def _truth_winners_from_meta(meta: Dict[str, Any]) -> Dict[Tuple[str, str, str], Tuple[str, str]]:
    """Read variant_winner_per_cell off a run's meta.json (avoids archetype dep)."""
    raw = meta.get("variant_winner_per_cell") or {}
    out: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in raw.items():
        parts = key.split("|") if "|" in key else key.split(",")
        s1, s2, s3 = [p.strip() for p in parts]
        if isinstance(arms, str):
            a1, a2 = arms.split("|") if "|" in arms else arms.split(",")
        else:
            a1, a2 = arms
        out[(s1, s2, s3)] = (str(a1), str(a2))
    return out


def _list_variants(merchant_root: Path) -> List[str]:
    if not merchant_root.exists():
        return []
    return sorted(
        p.name for p in merchant_root.iterdir()
        if p.is_dir() and p.name != "_summary"
    )


def _variant_baseline(merchant_root: Path, variant: str) -> Optional[Path]:
    return _latest_ts(merchant_root / variant)


def _merchant_baseline_fallback(repo: Path, m_lower: str) -> Optional[Path]:
    return _latest_ts(repo / "runs" / m_lower / "base" / "baseline")


def collect_pair_metrics(merchant: str, repo: Path = REPO) -> pd.DataFrame:
    """Walk runs/<m>/variants/ and return one row per (variant, rule) pair.

    Columns: variant, rule, days_run, ΔCR_pp, ΔPrepaid_pp, parity_match_rate,
    rule_truth_match_rate, decided_rate.
    """
    m_lower = merchant.lower()
    merchant_root = repo / "runs" / m_lower / "variants"
    rows: List[Dict[str, Any]] = []

    variants = _list_variants(merchant_root)
    fallback_baseline = _merchant_baseline_fallback(repo, m_lower)

    for variant in variants:
        baseline_dir = _variant_baseline(merchant_root, variant)
        if baseline_dir is None:
            baseline_dir = fallback_baseline
        if baseline_dir is None:
            warnings.warn(f"[merchant_leaderboard] {variant}: no baseline run; skipping all rules")
            continue
        try:
            base_agg = _aggregate(baseline_dir / "day_on_day.csv")
        except Exception as e:
            warnings.warn(f"[merchant_leaderboard] {variant}: baseline _aggregate failed: {e}")
            continue

        for rule in RULE_NAMES:
            rule_dir = _latest_ts(merchant_root / variant / rule)
            if rule_dir is None:
                continue
            try:
                rule_meta = json.loads((rule_dir / "meta.json").read_text())
                rule_agg = _aggregate(rule_dir / "day_on_day.csv")
                truth = _truth_winners_from_meta(rule_meta)
                if not truth:
                    base_meta = json.loads((baseline_dir / "meta.json").read_text())
                    truth = _truth_winners_from_meta(base_meta)
                parity = build_decision_parity(baseline_dir, rule_dir, truth)
                rule_term = _terminal_state_from_final_grid(rule_dir)
            except Exception as e:
                warnings.warn(f"[merchant_leaderboard] {variant} x {rule}: {e}")
                continue

            n = len(parity) if len(parity) else 27
            parity_match = int((parity["rule_vs_baseline"] == "match").sum())
            truth_match = int((parity["rule_vs_truth"] == "truth_match").sum()) if "rule_vs_truth" in parity.columns else 0
            decided = sum(1 for v in rule_term.values() if v["state"] != "in_progress")

            rows.append({
                "variant": variant,
                "rule": rule,
                "days_run": rule_meta.get("days_run"),
                "ΔCR_pp": round(rule_agg["CR%"] - base_agg["CR%"], 4),
                "ΔPrepaid_pp": round(rule_agg["Prepaid%"] - base_agg["Prepaid%"], 4),
                "parity_match_rate": round(parity_match / n, 4),
                "rule_truth_match_rate": round(truth_match / n, 4),
                "decided_rate": round(decided / 27, 4),
            })

    return pd.DataFrame(rows)


def aggregate_metrics(pair_df: pd.DataFrame) -> pd.DataFrame:
    """Per-rule mean across variants. Returns rule-indexed rollup table.

    Public for tests — pure function over a per-pair DataFrame.
    """
    if len(pair_df) == 0:
        return pd.DataFrame(
            columns=["rule", "n_variants_with_data", "mean_days_run", "mean_ΔCR_pp",
                     "mean_ΔPrepaid_pp", "mean_parity_match_rate",
                     "mean_truth_match_rate", "mean_decided_rate"]
        )
    grouped = pair_df.groupby("rule", as_index=False).agg(
        n_variants_with_data=("variant", "nunique"),
        mean_days_run=("days_run", "mean"),
        **{
            "mean_ΔCR_pp": ("ΔCR_pp", "mean"),
            "mean_ΔPrepaid_pp": ("ΔPrepaid_pp", "mean"),
            "mean_parity_match_rate": ("parity_match_rate", "mean"),
            "mean_truth_match_rate": ("rule_truth_match_rate", "mean"),
            "mean_decided_rate": ("decided_rate", "mean"),
        },
    )
    for c in ("mean_days_run", "mean_ΔCR_pp", "mean_ΔPrepaid_pp",
              "mean_parity_match_rate", "mean_truth_match_rate", "mean_decided_rate"):
        grouped[c] = grouped[c].round(4)
    return grouped


def _signed_span(val: float, unit: str = "pp") -> str:
    klass = "pos" if val > 0 else ("neg" if val < 0 else "")
    sign = "+" if val > 0 else ""
    return f'<span class="value {klass}">{sign}{val:.2f}{unit}</span>'


def _leaderboard_table_html(rollup: pd.DataFrame, sort_by: str = "mean_ΔCR_pp") -> str:
    """Render the rules-leaderboard table sorted by `sort_by` desc."""
    if len(rollup) == 0:
        return "<p><em>(no rule data)</em></p>"
    df = rollup.sort_values(sort_by, ascending=False).reset_index(drop=True)
    headers = ["rule", "n_variants", "mean_days_run", "mean_ΔCR_pp",
               "mean_ΔPrepaid_pp", "mean_overlap_with_V1 %",
               "mean_truth_match_rate", "mean_decided_rate"]
    rows = ["<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"]
    for _, r in df.iterrows():
        rows.append(
            "<tr>"
            f"<td>{r['rule']}</td>"
            f"<td>{int(r['n_variants_with_data'])}</td>"
            f"<td>{r['mean_days_run']:.1f}</td>"
            f"<td>{_signed_span(r['mean_ΔCR_pp'])}</td>"
            f"<td>{_signed_span(r['mean_ΔPrepaid_pp'])}</td>"
            f"<td>{r['mean_parity_match_rate']*100:.0f}%</td>"
            f"<td>{r['mean_truth_match_rate']:.2f}</td>"
            f"<td>{r['mean_decided_rate']:.2f}</td>"
            "</tr>"
        )
    return '<table class="leaderboard">\n' + "\n".join(rows) + "\n</table>\n"


def _rule_variant_heatmap(pair_df: pd.DataFrame) -> go.Figure:
    """Heatmap with rules on Y and variants on X, z=ΔCR_pp, hover shows days_run."""
    if len(pair_df) == 0:
        return go.Figure()
    variants = sorted(pair_df["variant"].unique())
    pivot = pair_df.pivot(index="rule", columns="variant", values="ΔCR_pp").reindex(
        index=RULE_NAMES, columns=variants
    )
    days_pivot = pair_df.pivot(index="rule", columns="variant", values="days_run").reindex(
        index=RULE_NAMES, columns=variants
    )
    z = pivot.values.tolist()
    text_rows: List[List[str]] = []
    for rule in RULE_NAMES:
        text_row: List[str] = []
        for v in variants:
            dcr = pivot.loc[rule, v] if v in pivot.columns else float("nan")
            days = days_pivot.loc[rule, v] if v in days_pivot.columns else float("nan")
            if pd.isna(dcr):
                text_row.append("—")
            else:
                days_txt = "—" if pd.isna(days) else f"{int(days)}d"
                text_row.append(f"{dcr:+.2f}pp<br>{days_txt}")
        text_rows.append(text_row)

    fig = go.Figure(go.Heatmap(
        z=z,
        x=variants,
        y=RULE_NAMES,
        text=text_rows,
        texttemplate="%{text}",
        colorscale="RdYlGn",
        zmid=0,
        hovertemplate="rule=%{y}<br>variant=%{x}<br>ΔCR=%{z:.2f}pp<extra></extra>",
        colorbar=dict(title="ΔCR (pp)"),
    ))
    fig.update_layout(
        title="ΔCR_pp per (rule, variant) — green favours the rule",
        xaxis=dict(tickangle=-30),
        margin=dict(l=140, r=20, t=50, b=120),
        height=380,
    )
    return fig


def _rule_tradeoff_scatter(rollup: pd.DataFrame) -> go.Figure:
    return scatter_tradeoff(
        x=rollup["mean_days_run"].tolist(),
        y=rollup["mean_ΔCR_pp"].tolist(),
        labels=rollup["rule"].tolist(),
        x_label="mean days_run (across variants)",
        y_label="mean ΔCR (pp) vs variant baseline",
        title="Rule-level tradeoff: speed vs CR lift (colour = ΔPrepaid)",
        color=rollup["mean_ΔPrepaid_pp"].tolist(),
        color_label="mean ΔPrepaid (pp)",
    )


def _headline_metrics(
    merchant: str,
    rollup: pd.DataFrame,
    pair_df: pd.DataFrame,
) -> str:
    n_rules = int(rollup["n_variants_with_data"].astype(bool).sum()) if len(rollup) else 0
    n_variants_total = int(pair_df["variant"].nunique()) if len(pair_df) else 0
    # Dominant rule = rule with highest mean parity_match_rate among those with n >= 3
    dominant = "—"
    eligible = rollup[rollup["n_variants_with_data"] >= 3] if len(rollup) else rollup
    if len(eligible):
        idx = eligible["mean_parity_match_rate"].idxmax()
        dominant = str(eligible.loc[idx, "rule"])
    if len(rollup):
        mean_days = rollup["mean_days_run"].mean()
        avg_days_saved = 60.0 - mean_days  # baselines run 60d in this project
        avg_str = f"{avg_days_saved:+.1f}"
        avg_klass = "pos" if avg_days_saved > 0 else ("neg" if avg_days_saved < 0 else "")
    else:
        avg_str = "—"
        avg_klass = ""
    return headline_block([
        ("merchant", merchant, ""),
        ("rules evaluated", str(n_rules), ""),
        ("variants covered", str(n_variants_total), ""),
        ("dominant rule (overlap w/ V1)", dominant, ""),
        ("avg days saved vs 60d", avg_str, avg_klass),
    ])


def render_merchant_leaderboard_card(
    merchant: str,
    out_dir: Optional[Path] = None,
) -> Path:
    """Render per-merchant cross-rule leaderboard HTML card.

    If `out_dir` is None, writes to
        runs/<m_lower>/variants/_summary/<utc_ts>/merchant_leaderboard_card.html.
    Returns the absolute path to the written HTML.
    """
    # touch cfg for case-folded merchant_dir + side-validation
    _ = load_merchant_config(merchant, REPO)
    m_lower = merchant.lower()

    pair_df = collect_pair_metrics(merchant, REPO)
    rollup = aggregate_metrics(pair_df)

    if out_dir is None:
        from shared.paths import next_run_name
        summary_root = REPO / "runs" / m_lower / "variants" / "_summary"
        summary_root.mkdir(parents=True, exist_ok=True)
        out_dir = summary_root / next_run_name(summary_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sections: List[Tuple[str, str]] = []
    sections.append(("Rules leaderboard (sorted by mean ΔCR_pp desc)",
                     _leaderboard_table_html(rollup, sort_by="mean_ΔCR_pp")))
    if len(rollup):
        sections.append(("Rule-level tradeoff", figure_to_html_chunk(_rule_tradeoff_scatter(rollup))))
    if len(pair_df):
        sections.append(("Per-(rule, variant) ΔCR heatmap",
                         figure_to_html_chunk(_rule_variant_heatmap(pair_df))))

    headline = _headline_metrics(merchant, rollup, pair_df)
    page = wrap_html(
        sections=sections,
        page_title=f"Merchant leaderboard — {merchant}",
        headline_html=headline,
        footer_html=(
            '<p class="meta">'
            f"Aggregated {len(pair_df)} (variant, rule) pairs across "
            f"{int(pair_df['variant'].nunique()) if len(pair_df) else 0} variants. "
            "ΔCR_pp / ΔPrepaid_pp computed vs each variant's own no-rule baseline."
            "</p>"
        ),
    )
    out_path = out_dir / "merchant_leaderboard_card.html"
    out_path.write_text(page, encoding="utf-8")
    return out_path
