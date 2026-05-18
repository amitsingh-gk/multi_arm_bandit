"""Combined HTML card for the two new measurements: convergence similarity + net outcome.

Reads the latest CSVs produced by:
  - scripts/convergence_similarity.py  →  _summary/<ts>/convergence_similarity.csv
  - scripts/net_outcome.py              →  _summary/<ts>/net_outcome.csv

Emits one self-contained HTML page with:
  - headline (variants, full-agreement, best ΔCR strategy)
  - net-outcome heatmap (strategies × variants, color = proj ΔCR_pp)
  - net-outcome table (full long form)
  - similarity: agreement-with-baseline heatmap (3 rules × variants)
  - similarity: truth-match heatmap (4 strategies × variants)
  - per-variant full-agreement bar chart
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config  # noqa: E402
from shared.paths import RUN_NAME_PATTERN, next_run_name  # noqa: E402
from viz._chart_utils import figure_to_html_chunk, headline_block, wrap_html  # noqa: E402


STRATEGIES = ["baseline", "hard_stop", "traffic_convergence", "long_tail_projection"]
RULES_ONLY = STRATEGIES[1:]


def _latest_with_file(parent: Path, filename: str) -> Optional[Path]:
    if not parent.exists():
        return None
    cands = sorted(
        p for p in parent.iterdir()
        if p.is_dir() and RUN_NAME_PATTERN.match(p.name) and (p / filename).exists()
    )
    return cands[-1] / filename if cands else None


def _delta_heatmap(
    df: pd.DataFrame,
    *,
    index_col: str,
    columns_col: str,
    value_col: str,
    title: str,
    z_label: str,
    cmid: float = 0.0,
    rows_order: Optional[List[str]] = None,
    cell_text_fmt: str = "{:+.2f}",
) -> go.Figure:
    pivot = df.pivot(index=index_col, columns=columns_col, values=value_col)
    if rows_order is not None:
        pivot = pivot.reindex(index=rows_order)
    cols = list(pivot.columns)
    rows = list(pivot.index)
    z = pivot.values.tolist()
    text = [[cell_text_fmt.format(v) if pd.notna(v) else "—" for v in row] for row in z]
    fig = go.Figure(go.Heatmap(
        z=z,
        x=cols,
        y=rows,
        text=text,
        texttemplate="%{text}",
        colorscale="RdYlGn",
        zmid=cmid,
        hovertemplate=f"{index_col}=%{{y}}<br>{columns_col}=%{{x}}<br>{z_label}=%{{z}}<extra></extra>",
        colorbar=dict(title=z_label),
    ))
    fig.update_layout(
        title=title,
        margin=dict(l=160, r=20, t=50, b=120),
        xaxis=dict(tickangle=-30),
        height=380,
    )
    return fig


def _net_outcome_heatmap(net_df: pd.DataFrame) -> go.Figure:
    rules = net_df[net_df["strategy"] != "baseline"].copy()
    return _delta_heatmap(
        rules,
        index_col="strategy",
        columns_col="variant",
        value_col="ΔCR_pp",
        title="Projected ΔCR_pp vs each variant's baseline (steady-state)",
        z_label="ΔCR (pp)",
        rows_order=RULES_ONLY,
        cell_text_fmt="{:+.3f}",
    )


def _net_outcome_prepaid_heatmap(net_df: pd.DataFrame) -> go.Figure:
    rules = net_df[net_df["strategy"] != "baseline"].copy()
    return _delta_heatmap(
        rules,
        index_col="strategy",
        columns_col="variant",
        value_col="ΔPrepaid_pp",
        title="Projected ΔPrepaid_pp vs each variant's baseline (steady-state)",
        z_label="ΔPrepaid (pp)",
        rows_order=RULES_ONLY,
        cell_text_fmt="{:+.3f}",
    )


def _similarity_truth_heatmap(sim_df: pd.DataFrame) -> go.Figure:
    """Cells per (strategy, variant) where strategy_winner == ground_truth, decided cells only."""
    variants = sorted(sim_df["variant"].unique())
    z: List[List[float]] = []
    text: List[List[str]] = []
    for strat in STRATEGIES:
        z_row: List[float] = []
        t_row: List[str] = []
        for v in variants:
            sub = sim_df[sim_df["variant"] == v]
            decided = sub[sub[strat] != "in_progress"]
            n_match = int((decided[strat] == decided["ground_truth"]).sum())
            n_total = len(sub)
            z_row.append(n_match / n_total if n_total else 0.0)
            t_row.append(f"{n_match}/{n_total}")
        z.append(z_row)
        text.append(t_row)
    fig = go.Figure(go.Heatmap(
        z=z,
        x=variants,
        y=STRATEGIES,
        text=text,
        texttemplate="%{text}",
        colorscale="RdYlGn",
        zmid=0.5,
        zmin=0.0,
        zmax=1.0,
        hovertemplate="strategy=%{y}<br>variant=%{x}<br>match_rate=%{z:.2f}<extra></extra>",
        colorbar=dict(title="match rate"),
    ))
    fig.update_layout(
        title="Truth-match (strategy winner == ground truth) — out of 27",
        margin=dict(l=160, r=20, t=50, b=120),
        xaxis=dict(tickangle=-30),
        height=380,
    )
    return fig


def _similarity_baseline_agreement_heatmap(sim_df: pd.DataFrame) -> go.Figure:
    """Rule-vs-baseline agreement rate among cells both decided. 3 rules × variants."""
    variants = sorted(sim_df["variant"].unique())
    z: List[List[float]] = []
    text: List[List[str]] = []
    for rule in RULES_ONLY:
        z_row: List[float] = []
        t_row: List[str] = []
        for v in variants:
            sub = sim_df[sim_df["variant"] == v]
            mask = (sub["baseline"] != "in_progress") & (sub[rule] != "in_progress")
            both = sub[mask]
            n_match = int((both[rule] == both["baseline"]).sum())
            n_both = len(both)
            z_row.append(n_match / n_both if n_both else 0.0)
            t_row.append(f"{n_match}/{n_both}")
        z.append(z_row)
        text.append(t_row)
    fig = go.Figure(go.Heatmap(
        z=z,
        x=variants,
        y=RULES_ONLY,
        text=text,
        texttemplate="%{text}",
        colorscale="RdYlGn",
        zmid=0.5,
        zmin=0.0,
        zmax=1.0,
        hovertemplate="rule=%{y}<br>variant=%{x}<br>agreement=%{z:.2f}<extra></extra>",
        colorbar=dict(title="agreement rate"),
    ))
    fig.update_layout(
        title="Rule-vs-baseline agreement — cells decided by both (rate)",
        margin=dict(l=160, r=20, t=50, b=120),
        xaxis=dict(tickangle=-30),
        height=320,
    )
    return fig


def _full_agreement_bar(sim_df: pd.DataFrame) -> go.Figure:
    variants = sorted(sim_df["variant"].unique())
    counts: List[int] = []
    totals: List[int] = []
    for v in variants:
        sub = sim_df[sim_df["variant"] == v]
        counts.append(int(sub["full_agreement"].sum()))
        totals.append(len(sub))
    fig = go.Figure(go.Bar(
        x=variants,
        y=counts,
        text=[f"{c}/{t}" for c, t in zip(counts, totals)],
        textposition="outside",
        marker_color="#1f77b4",
        hovertemplate="%{x}: %{text} cells<extra></extra>",
    ))
    fig.update_layout(
        title="Full-agreement cells per variant (all 4 strategies pick same winner)",
        yaxis_title="cells (out of 27)",
        margin=dict(l=40, r=20, t=50, b=80),
        height=340,
        xaxis=dict(tickangle=-30),
    )
    return fig


def _net_outcome_table_html(net_df: pd.DataFrame) -> str:
    cols = ["variant", "strategy", "days_run", "status", "cells_decided",
            "proj_CR%", "ΔCR_pp", "proj_Prepaid%", "ΔPrepaid_pp"]
    df = net_df[cols].copy()
    rows_html = ["<tr>" + "".join(f"<th>{c}</th>" for c in cols) + "</tr>"]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if isinstance(v, float):
                if c.startswith("Δ"):
                    klass = "ok" if v > 0 else ("warn" if v < 0 else "")
                    cells.append(f'<td class="{klass}">{v:+.4f}</td>')
                else:
                    cells.append(f"<td>{v:.4f}</td>")
            else:
                cells.append(f"<td>{v}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    return '<table class="parity">\n' + "\n".join(rows_html) + "\n</table>\n"


def _headline(net_df: pd.DataFrame, sim_df: pd.DataFrame, merchant: str) -> str:
    n_variants = int(sim_df["variant"].nunique()) if len(sim_df) else 0

    rules_only = net_df[net_df["strategy"] != "baseline"]
    if len(rules_only):
        mean_delta = rules_only.groupby("strategy")["ΔCR_pp"].mean()
        best_idx = mean_delta.idxmax()
        best_value = float(mean_delta.max())
        best_strategy = str(best_idx)
        best_klass = "pos" if best_value > 0 else ("neg" if best_value < 0 else "")
        best_value_str = f"{best_value:+.3f}pp"
    else:
        best_strategy = "—"
        best_value_str = "—"
        best_klass = ""

    full_agree_total = int(sim_df["full_agreement"].sum()) if len(sim_df) else 0
    total_cells = len(sim_df) if len(sim_df) else 0
    full_str = f"{full_agree_total}/{total_cells}" if total_cells else "—"

    return headline_block([
        ("merchant", merchant, ""),
        ("variants", str(n_variants), ""),
        ("best strategy (mean ΔCR_pp)", best_strategy, ""),
        ("best mean ΔCR_pp", best_value_str, best_klass),
        ("full-agreement cells", full_str, ""),
    ])


def render_measurement_card(
    merchant: str,
    out_dir: Optional[Path] = None,
) -> Path:
    """Render the combined convergence_similarity + net_outcome card.

    If `out_dir` is None, writes to runs/<m_lower>/variants/_summary/<next_run>/measurement_card.html.
    Returns the absolute path to the written HTML.
    """
    cfg = load_merchant_config(merchant, REPO)
    m_lower = cfg.merchant_dir.name.lower()
    summary_root = REPO / "runs" / m_lower / "variants" / "_summary"

    sim_path = _latest_with_file(summary_root, "convergence_similarity.csv")
    net_path = _latest_with_file(summary_root, "net_outcome.csv")

    if sim_path is None or net_path is None:
        raise SystemExit(
            "missing measurement CSVs. Run:\n"
            f"  python scripts/convergence_similarity.py --merchant {merchant}\n"
            f"  python scripts/net_outcome.py --merchant {merchant}"
        )

    sim_df = pd.read_csv(sim_path)
    net_df = pd.read_csv(net_path)

    if out_dir is None:
        summary_root.mkdir(parents=True, exist_ok=True)
        out_dir = summary_root / next_run_name(summary_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sections: List[Tuple[str, str]] = []
    sections.append(("Projected ΔCR_pp (steady-state) — green favours the rule",
                     figure_to_html_chunk(_net_outcome_heatmap(net_df))))
    sections.append(("Projected ΔPrepaid_pp (steady-state)",
                     figure_to_html_chunk(_net_outcome_prepaid_heatmap(net_df))))
    sections.append(("Net outcome — full table",
                     _net_outcome_table_html(net_df)))
    sections.append(("Truth-match rate (strategy winner == ground truth) — out of 27 per cell",
                     figure_to_html_chunk(_similarity_truth_heatmap(sim_df))))
    sections.append(("Rule-vs-baseline agreement — among cells decided by both",
                     figure_to_html_chunk(_similarity_baseline_agreement_heatmap(sim_df))))
    sections.append(("Full-agreement cells per variant",
                     figure_to_html_chunk(_full_agreement_bar(sim_df))))

    headline_html = _headline(net_df, sim_df, merchant)
    footer_html = (
        '<p class="meta">'
        f"Sources: <code>{sim_path.relative_to(REPO)}</code> + "
        f"<code>{net_path.relative_to(REPO)}</code>. "
        "Projected metrics = Σ pmf[cell] × cr_truth[cell, strategy_winner[cell]] "
        "across the variant archetype's joint cell PMF. Undecided cells project as control."
        "</p>"
    )

    page = wrap_html(
        sections=sections,
        page_title=f"Measurement card — {merchant}",
        headline_html=headline_html,
        footer_html=footer_html,
    )
    out_path = out_dir / "measurement_card.html"
    out_path.write_text(page, encoding="utf-8")
    return out_path
