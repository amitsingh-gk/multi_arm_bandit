"""Render an HTML card for one (variant x rule) simulator run.

Five sections: headline banner, daily CR/Prepaid time series, 27-cell parity
heatmap, per-arm CR/Prepaid bars, decision-parity table. Reuses
`build_decision_parity` from scripts/compare_rule_to_baseline.py to keep the
visualization's decision math in lockstep with the analysis pipeline.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.compare_rule_to_baseline import build_decision_parity  # noqa: E402

from viz._chart_utils import (  # noqa: E402
    decision_parity_table,
    figure_to_html_chunk,
    headline_block,
    heatmap_27cells,
    wrap_html,
)

from shared.paths import RUN_NAME_PATTERN as _TS_PATTERN  # noqa: E402
_ARM_ORDER = ["0,0", "0,1", "1,0", "1,1", "control,control"]


def _ratios(df: pd.DataFrame) -> pd.DataFrame:
    """Add CR_pct / Prepaid_pct columns to a frame with requests/orders/prepaid_orders."""
    df = df.copy()
    df["CR_pct"] = (df["orders"] / df["requests"].where(df["requests"] > 0, 1)) * 100
    df["Prepaid_pct"] = (df["prepaid_orders"] / df["orders"].where(df["orders"] > 0, 1)) * 100
    return df


def _aggregate_total(path: Path) -> Dict[str, float]:
    """Whole-run aggregate from a day_on_day.csv (mirror of scripts/rule_performance.py:_aggregate)."""
    df = pd.read_csv(path, encoding="utf-8-sig")
    req, ord_, pp = int(df["requests"].sum()), int(df["orders"].sum()), int(df["prepaid_orders"].sum())
    cr = (ord_ / req) if req > 0 else 0.0
    prepaid = (pp / ord_) if ord_ > 0 else 0.0
    return {"CR_pct": cr * 100, "Prepaid_pct": prepaid * 100}


def _autodiscover_baseline(rule_run_dir: Path) -> Path:
    """The most-recent timestamp dir directly under the variant root (siblings of the rule subdir)."""
    variant_root = rule_run_dir.parent.parent
    candidates = sorted(
        p for p in variant_root.iterdir()
        if p.is_dir() and _TS_PATTERN.match(p.name)
    )
    if not candidates:
        raise FileNotFoundError(
            f"no variant-baseline timestamp dir under {variant_root}; pass baseline_run_dir explicitly"
        )
    return candidates[-1]


def _ground_truth_from_meta(meta: Dict[str, Any]) -> Dict[Tuple[str, str, str], Tuple[str, str]]:
    """variant_winner_per_cell (pipe-keyed) -> {(S1,S2,S3): (A1,A2)}."""
    out: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in (meta.get("variant_winner_per_cell") or {}).items():
        s1, s2, s3 = [p.strip() for p in key.split("|" if "|" in key else ",")]
        if isinstance(arms, str):
            a1, a2 = arms.split("|" if "|" in arms else ",")
        else:
            a1, a2 = arms
        out[(s1, s2, s3)] = (str(a1), str(a2))
    return out


def parity_to_heatmap_values(
    parity: pd.DataFrame,
) -> Tuple[Dict[Tuple[str, str, str], float], Dict[Tuple[str, str, str], str]]:
    """Map parity["rule_vs_baseline"] -> {cell: 1.0 match / 0.0 differ / 0.5 one-sided / None}."""
    rvb_map = {"match": 1.0, "differ": 0.0,
               "rule_decided_baseline_did_not": 0.5,
               "baseline_decided_rule_did_not": 0.5}
    values: Dict[Tuple[str, str, str], float] = {}
    labels: Dict[Tuple[str, str, str], str] = {}
    for _, r in parity.iterrows():
        cell = (r["S1"], r["S2"], r["S3"])
        values[cell] = rvb_map.get(r["rule_vs_baseline"])  # type: ignore[assignment]
        labels[cell] = f"{r['rule_winner']}<br>vs<br>{r['baseline_winner']}"
    return values, labels


def _daily_aggregate(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    g = df.groupby("date", as_index=False).agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
        prepaid_orders=("prepaid_orders", "sum"),
    )
    return _ratios(g)


def _arm_aggregate(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    df["actions"] = df["actions_json"].map(
        lambda s: f"{json.loads(s)['A1']},{json.loads(s)['A2']}"
    )
    g = df.groupby("actions", as_index=False).agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
        prepaid_orders=("prepaid_orders", "sum"),
    )
    g = _ratios(g).set_index("actions").reindex(_ARM_ORDER).reset_index()
    return g


def _daily_timeseries_fig(rule_daily: pd.DataFrame, baseline_daily: pd.DataFrame) -> go.Figure:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                        subplot_titles=("Daily CR (%)", "Daily Prepaid (%)"),
                        vertical_spacing=0.12)
    pairs = [
        (1, "CR_pct", "rule (CR)", "#1f77b4", "solid"),
        (1, "CR_pct", "baseline (CR)", "#888", "dot"),
        (2, "Prepaid_pct", "rule (Prepaid)", "#2ca02c", "solid"),
        (2, "Prepaid_pct", "baseline (Prepaid)", "#bbb", "dot"),
    ]
    for i, (row, col, name, color, dash) in enumerate(pairs):
        src = rule_daily if i % 2 == 0 else baseline_daily
        fig.add_trace(go.Scatter(
            x=src["date"], y=src[col], mode="lines+markers", name=name,
            line=dict(color=color, dash=dash),
        ), row=row, col=1)
    fig.update_layout(margin=dict(l=40, r=20, t=50, b=40), height=520,
                      legend=dict(orientation="h", y=-0.12))
    return fig


def _per_arm_fig(rule_dod: Path, baseline_dod: Path) -> go.Figure:
    r = _arm_aggregate(rule_dod)
    b = _arm_aggregate(baseline_dod)
    fig = make_subplots(rows=1, cols=2, subplot_titles=("CR (%) per arm", "Prepaid (%) per arm"))
    fig.add_trace(go.Bar(x=_ARM_ORDER, y=r["CR_pct"], name="rule", marker_color="#1f77b4"), row=1, col=1)
    fig.add_trace(go.Bar(x=_ARM_ORDER, y=b["CR_pct"], name="baseline", marker_color="#888"), row=1, col=1)
    fig.add_trace(go.Bar(x=_ARM_ORDER, y=r["Prepaid_pct"], name="rule (Prepaid)",
                         marker_color="#2ca02c", showlegend=False), row=1, col=2)
    fig.add_trace(go.Bar(x=_ARM_ORDER, y=b["Prepaid_pct"], name="baseline (Prepaid)",
                         marker_color="#bbb", showlegend=False), row=1, col=2)
    fig.update_layout(barmode="group", margin=dict(l=40, r=20, t=50, b=40), height=400,
                      legend=dict(orientation="h", y=-0.18))
    return fig


def _signed_class(delta: float) -> str:
    if delta > 0:
        return "pos"
    if delta < 0:
        return "neg"
    return ""


def render_rule_eval_card(
    rule_run_dir: Path,
    baseline_run_dir: Optional[Path] = None,
) -> Path:
    """Render an HTML card for one (variant x rule) run.

    Writes to `rule_run_dir/rule_eval_card.html` and returns that path. If
    `baseline_run_dir` is None, auto-discovers the most-recent direct timestamp
    subdir under `rule_run_dir.parent.parent` (the variant root).
    """
    rule_run_dir = Path(rule_run_dir)
    if baseline_run_dir is None:
        baseline_run_dir = _autodiscover_baseline(rule_run_dir)
    baseline_run_dir = Path(baseline_run_dir)

    rule_meta = json.loads((rule_run_dir / "meta.json").read_text())

    rule_agg = _aggregate_total(rule_run_dir / "day_on_day.csv")
    base_agg = _aggregate_total(baseline_run_dir / "day_on_day.csv")
    d_cr = rule_agg["CR_pct"] - base_agg["CR_pct"]
    d_prepaid = rule_agg["Prepaid_pct"] - base_agg["Prepaid_pct"]

    variant_name = rule_meta.get("variant_name", "?")
    rule_name = rule_meta.get("rule_name", rule_run_dir.parent.name)
    merchant = rule_meta.get("merchant", "?")

    headline_html = headline_block([
        ("rule", str(rule_name), ""),
        ("variant", str(variant_name), ""),
        ("merchant", str(merchant), ""),
        ("days_run", str(rule_meta.get("days_run", "?")), ""),
        ("rule_status", str(rule_meta.get("status", "?")), ""),
        ("ΔCR (pp)", f"{d_cr:+.2f}", _signed_class(d_cr)),
        ("ΔPrepaid (pp)", f"{d_prepaid:+.2f}", _signed_class(d_prepaid)),
    ])

    rule_daily = _daily_aggregate(rule_run_dir / "day_on_day.csv")
    base_daily = _daily_aggregate(baseline_run_dir / "day_on_day.csv")

    truth = _ground_truth_from_meta(rule_meta)
    parity = build_decision_parity(baseline_run_dir, rule_run_dir, truth)
    heat_values, heat_labels = parity_to_heatmap_values(parity)
    heat_fig = heatmap_27cells(
        heat_values,
        title="Rule vs baseline winner per cell (1=match, 0=differ, 0.5=one-sided)",
        cmid=0.5, colorscale="RdYlGn",
        text_by_cell=heat_labels, z_label="match",
    )

    sections = [
        ("Daily CR + Prepaid", figure_to_html_chunk(_daily_timeseries_fig(rule_daily, base_daily))),
        ("Decision parity heatmap (27 cells)", figure_to_html_chunk(heat_fig)),
        ("Per-arm CR / Prepaid",
         figure_to_html_chunk(_per_arm_fig(rule_run_dir / "day_on_day.csv",
                                           baseline_run_dir / "day_on_day.csv"))),
        ("Decision parity (per-cell)", decision_parity_table(parity)),
    ]
    page_title = f"Rule eval: {variant_name} x {rule_name}"
    html = wrap_html(sections, page_title=page_title, headline_html=headline_html)

    out_path = rule_run_dir / "rule_eval_card.html"
    out_path.write_text(html, encoding="utf-8")
    return out_path
