"""Per-(merchant, variant) cross-rule HTML card.

For ONE (merchant, variant), compares all three convergence rules
(`hard_stop`, `traffic_convergence`, `long_tail_projection`) side-by-side
against the V1 baseline (no-rule run). Closes the gap between per-rule
(`variant_comparison_card`) and per-merchant (`merchant_leaderboard_card`)
views by giving a single page that holds one variant constant.

Public: `render_variant_rules_card(merchant, variant, out_dir=None) -> Path`.
"""
from __future__ import annotations

import json
import re
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.compare_rule_to_baseline import (  # noqa: E402
    _terminal_state_from_final_grid, build_decision_parity,
)
from scripts.rule_performance import _aggregate  # noqa: E402
from viz._chart_utils import (  # noqa: E402
    CELLS_27, figure_to_html_chunk, headline_block, scatter_tradeoff, wrap_html,
)

from shared.paths import RUN_NAME_PATTERN  # noqa: E402

RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]
BASELINE_LABEL = "V1 baseline"


def _latest_ts(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cs = sorted(p for p in parent.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name))
    return cs[-1] if cs else None


def _truth_from_meta(meta: Dict[str, Any]) -> Dict[Tuple[str, str, str], Tuple[str, str]]:
    """`variant_winner_per_cell` (pipe-separated keys) -> {(S1,S2,S3): (A1,A2)}."""
    out: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in (meta.get("variant_winner_per_cell") or {}).items():
        parts = key.split("|") if "|" in key else key.split(",")
        s1, s2, s3 = [p.strip() for p in parts]
        a1, a2 = (arms.split("|") if "|" in arms else arms.split(",")) if isinstance(arms, str) else arms
        out[(s1, s2, s3)] = (str(a1), str(a2))
    return out


def _winner_str(winner: Optional[Tuple[str, str]]) -> str:
    return "—" if winner is None else f"{winner[0]},{winner[1]}"


def _signed_span(v: float, decimals: int = 2) -> str:
    klass = "pos" if v > 0 else ("neg" if v < 0 else "")
    sign = "+" if v > 0 else ""
    cls_attr = f' class="{klass}"' if klass else ""
    return f'<span{cls_attr}>{sign}{v:.{decimals}f}</span>'


def _daily_aggregate(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    g = df.groupby("date", as_index=False).agg(
        requests=("requests", "sum"), orders=("orders", "sum"),
        prepaid_orders=("prepaid_orders", "sum"),
    )
    g["CR_pct"] = (g["orders"] / g["requests"].where(g["requests"] > 0, 1)) * 100
    g["Prepaid_pct"] = (g["prepaid_orders"] / g["orders"].where(g["orders"] > 0, 1)) * 100
    return g


@dataclass
class RunData:
    """Per-run computed bundle. label is 'V1 baseline' or a rule name."""
    label: str
    run_dir: Path
    meta: Dict[str, Any]
    days_run: Optional[int]
    cr_pct: float
    prepaid_pct: float
    daily: pd.DataFrame
    terminal: Dict[Tuple[str, str, str], Dict[str, Any]]


def _load_run(run_dir: Path, label: str) -> RunData:
    meta = json.loads((run_dir / "meta.json").read_text())
    agg = _aggregate(run_dir / "day_on_day.csv")
    return RunData(
        label=label, run_dir=run_dir, meta=meta, days_run=meta.get("days_run"),
        cr_pct=float(agg["CR%"]), prepaid_pct=float(agg["Prepaid%"]),
        daily=_daily_aggregate(run_dir / "day_on_day.csv"),
        terminal=_terminal_state_from_final_grid(run_dir),
    )


def _row_metrics(
    rd: RunData, baseline: RunData,
    truth: Dict[Tuple[str, str, str], Tuple[str, str]], is_baseline_row: bool,
) -> Dict[str, Any]:
    """One leaderboard row. For the baseline row, parity is trivially 1.0."""
    decided = sum(1 for v in rd.terminal.values() if v["state"] != "in_progress")
    truth_match = sum(
        1 for cell, info in rd.terminal.items()
        if (gt := truth.get(cell)) and info["winner"] is not None
        and tuple(map(str, info["winner"])) == gt
    )
    if is_baseline_row:
        parity_match_rate: Optional[float] = 1.0
    else:
        try:
            parity = build_decision_parity(baseline.run_dir, rd.run_dir, truth)
            parity_match_rate = float((parity["rule_vs_baseline"] == "match").sum()) / max(len(parity), 1)
        except Exception as e:  # pragma: no cover - defensive
            warnings.warn(f"[variant_rules_card] parity failed for {rd.label}: {e}")
            parity_match_rate = None
    return {
        "label": rd.label, "days_run": rd.days_run,
        "cr_pct": rd.cr_pct, "prepaid_pct": rd.prepaid_pct,
        "delta_cr_pp": rd.cr_pct - baseline.cr_pct,
        "delta_prepaid_pp": rd.prepaid_pct - baseline.prepaid_pct,
        "parity_match_rate": parity_match_rate,
        "truth_match_rate": truth_match / 27.0,
        "decided_rate": (decided / 27.0) if rd.terminal else 0.0,
    }


def _leaderboard_table_html(rows: List[Dict[str, Any]]) -> str:
    headers = ["rule", "days_run", "CR%", "Prepaid%", "ΔCR_pp", "ΔPrepaid_pp",
               "overlap_with_V1 %", "truth_match_rate", "decided_rate"]
    out = ["<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"]
    for r in rows:
        overlap = "—" if r["parity_match_rate"] is None else f"{r['parity_match_rate']*100:.0f}%"
        days = "—" if r["days_run"] is None else str(r["days_run"])
        out.append(
            f"<tr><td>{r['label']}</td><td>{days}</td>"
            f"<td>{r['cr_pct']:.2f}</td><td>{r['prepaid_pct']:.2f}</td>"
            f"<td>{_signed_span(r['delta_cr_pp'])}</td>"
            f"<td>{_signed_span(r['delta_prepaid_pp'])}</td>"
            f"<td>{overlap}</td><td>{r['truth_match_rate']:.2f}</td>"
            f"<td>{r['decided_rate']:.2f}</td></tr>"
        )
    return '<table class="leaderboard">\n' + "\n".join(out) + "\n</table>\n"


def build_per_cell_row(
    cell: Tuple[str, str, str], runs_by_label: Dict[str, RunData],
    baseline_label: str, rule_labels: List[str],
    truth: Dict[Tuple[str, str, str], Tuple[str, str]],
) -> Dict[str, str]:
    """Per-cell winner row for the 27-cell table. Pure function — used by tests."""
    out: Dict[str, str] = {"S1": cell[0], "S2": cell[1], "S3": cell[2]}
    base_winner = runs_by_label[baseline_label].terminal.get(cell, {"winner": None}).get("winner")
    out[f"{baseline_label}_winner"] = _winner_str(base_winner)
    for rl in rule_labels:
        rwin = runs_by_label[rl].terminal.get(cell, {"winner": None}).get("winner")
        out[f"{rl}_winner"] = _winner_str(rwin)
        out[f"{rl}_diff"] = "diff" if rwin != base_winner else "same"
    gt = truth.get(cell)
    out["ground_truth"] = _winner_str(gt) if gt else "—"
    return out


def _per_cell_table_html(
    runs_by_label: Dict[str, RunData], baseline_label: str,
    rule_labels: List[str], truth: Dict[Tuple[str, str, str], Tuple[str, str]],
) -> str:
    headers = ["S1", "S2", "S3", baseline_label] + rule_labels + ["ground_truth"]
    out = ["<tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>"]
    for cell in CELLS_27:
        r = build_per_cell_row(cell, runs_by_label, baseline_label, rule_labels, truth)
        cells = [f"<td>{r['S1']}</td><td>{r['S2']}</td><td>{r['S3']}</td>",
                 f"<td>{r[f'{baseline_label}_winner']}</td>"]
        for rl in rule_labels:
            klass = "warn" if r[f"{rl}_diff"] == "diff" else ""
            cells.append(f'<td class="{klass}">{r[f"{rl}_winner"]}</td>')
        cells.append(f"<td>{r['ground_truth']}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    return '<table class="parity">\n' + "\n".join(out) + "\n</table>\n"


def _daily_timeseries_fig(runs: List[RunData], col: str, y_label: str, title: str) -> go.Figure:
    """One line per run; col is 'CR_pct' or 'Prepaid_pct'. x = day index."""
    palette = ["#888", "#1f77b4", "#2ca02c", "#d62728"]
    fig = go.Figure()
    for i, rd in enumerate(runs):
        fig.add_trace(go.Scatter(
            x=list(range(1, len(rd.daily) + 1)), y=rd.daily[col],
            mode="lines+markers", name=rd.label,
            line=dict(color=palette[i % len(palette)], dash="dot" if i == 0 else "solid"),
            hovertemplate=f"{rd.label}<br>day %{{x}}<br>{y_label}: %{{y:.2f}}<extra></extra>",
        ))
    fig.update_layout(
        title=title, xaxis_title="day index", yaxis_title=y_label,
        margin=dict(l=40, r=20, t=50, b=40), height=380,
        legend=dict(orientation="h", y=-0.18),
    )
    return fig


def _best_rule_label(rows: List[Dict[str, Any]]) -> str:
    """Lowest days_run among rules deciding >=50% of cells; tiebreak highest ΔCR_pp."""
    eligible = [r for r in rows if r["decided_rate"] >= 0.5 and r["days_run"] is not None]
    if not eligible:
        return "—"
    eligible.sort(key=lambda r: (r["days_run"], -r["delta_cr_pp"]))
    return str(eligible[0]["label"])


def render_variant_rules_card(
    merchant: str, variant: str, out_dir: Optional[Path] = None,
) -> Path:
    """Render per-(merchant, variant) cross-rule HTML card.

    For ONE (merchant, variant), compares all rules in RULE_NAMES + V1 baseline.
    If `out_dir` is None, writes to
        runs/<m_lower>/variants/<variant>/variant_rules_card.html
    Returns the absolute path.
    """
    m_lower = merchant.lower()
    vroot = REPO / "runs" / m_lower / "variants" / variant
    if not vroot.exists():
        raise FileNotFoundError(f"variant runs root missing: {vroot}")
    baseline_dir = _latest_ts(vroot)
    if baseline_dir is None:
        raise FileNotFoundError(f"no V1-baseline timestamp dir under {vroot}")

    baseline_run = _load_run(baseline_dir, BASELINE_LABEL)
    truth = _truth_from_meta(baseline_run.meta)

    rule_runs: List[RunData] = []
    for rule in RULE_NAMES:
        rdir = _latest_ts(vroot / rule)
        if rdir is None:
            warnings.warn(f"[variant_rules_card] no runs for rule '{rule}' under {vroot / rule}; skipping")
            continue
        rd = _load_run(rdir, rule)
        if not truth:
            truth = _truth_from_meta(rd.meta)
        rule_runs.append(rd)

    runs_by_label: Dict[str, RunData] = {BASELINE_LABEL: baseline_run}
    for rd in rule_runs:
        runs_by_label[rd.label] = rd

    baseline_row = _row_metrics(baseline_run, baseline_run, truth, is_baseline_row=True)
    rule_rows = [_row_metrics(rd, baseline_run, truth, is_baseline_row=False) for rd in rule_runs]
    table_rows = [baseline_row] + rule_rows

    headline_html = headline_block([
        ("merchant", merchant, ""), ("variant", variant, ""),
        ("V1 baseline days_run", str(baseline_run.days_run or "—"), ""),
        ("V1 baseline CR%", f"{baseline_run.cr_pct:.2f}", ""),
        ("V1 baseline Prepaid%", f"{baseline_run.prepaid_pct:.2f}", ""),
        ("rules compared", str(len(rule_runs)), ""),
        ("best rule", _best_rule_label(rule_rows), ""),
    ])

    sections: List[Tuple[str, str]] = []
    # 1. Rules comparison table.
    sections.append(("Rules comparison vs V1 baseline", _leaderboard_table_html(table_rows)))

    # 2. Tradeoff scatter + V1-baseline reference point.
    if rule_rows:
        days_x = [r["days_run"] if r["days_run"] is not None else 0 for r in rule_rows]
        tradeoff = scatter_tradeoff(
            x=days_x, y=[r["delta_cr_pp"] for r in rule_rows],
            labels=[r["label"] for r in rule_rows],
            x_label="days_run", y_label="ΔCR (pp) vs V1 baseline",
            title=f"Speed vs CR retention — {merchant} / {variant}",
            color=[r["delta_prepaid_pp"] for r in rule_rows], color_label="ΔPrepaid (pp)",
        )
        if baseline_run.days_run is not None:
            tradeoff.add_scatter(
                x=[baseline_run.days_run], y=[0.0], mode="markers+text",
                text=["V1 baseline"], textposition="bottom center",
                marker=dict(size=14, color="#888", symbol="diamond",
                            line=dict(width=1, color="white")),
                name="V1 baseline", showlegend=False,
                hovertemplate="V1 baseline<br>days_run: %{x}<br>ΔCR: 0<extra></extra>",
            )
        sections.append(("Tradeoff: speed vs CR retention", figure_to_html_chunk(tradeoff)))

    # 3. Per-cell winner table.
    rule_labels = [rd.label for rd in rule_runs]
    sections.append((
        "Per-cell winners (cells differing from V1 baseline are highlighted)",
        _per_cell_table_html(runs_by_label, BASELINE_LABEL, rule_labels, truth),
    ))

    # 4. Daily CR + Daily Prepaid time series.
    all_runs = [baseline_run] + rule_runs
    sections.append((
        "Daily CR time series",
        figure_to_html_chunk(_daily_timeseries_fig(all_runs, "CR_pct", "CR (%)", "Daily CR (%)")),
    ))
    sections.append((
        "Daily Prepaid time series",
        figure_to_html_chunk(_daily_timeseries_fig(all_runs, "Prepaid_pct", "Prepaid (%)",
                                                  "Daily Prepaid (%)")),
    ))

    html = wrap_html(sections, page_title=f"Variant rules card — {merchant} / {variant}",
                     headline_html=headline_html)
    if out_dir is None:
        out_dir = vroot
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "variant_rules_card.html"
    out_path.write_text(html, encoding="utf-8")
    return out_path
