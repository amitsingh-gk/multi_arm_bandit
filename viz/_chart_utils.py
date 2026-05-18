"""Plotly chart helpers shared by viz/*_card.py modules.

Every card builds a list of (title, html_chunk) sections and wraps them with
`wrap_html`. Each chunk is either a Plotly figure rendered with `include_plotlyjs=False`
(the wrapper embeds Plotly once via CDN) or a plain HTML string (e.g., a table).

All charts return a `plotly.graph_objects.Figure`; call `.to_html(...)` at the
section-assembly site or use `figure_to_html_chunk` for the standard flags.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd
import plotly.graph_objects as go


CELLS_27 = [(s1, s2, s3) for s1 in ("L", "M", "H") for s2 in ("L", "M", "H") for s3 in ("L", "M", "H")]


def bar_with_baseline(
    values: Sequence[float],
    labels: Sequence[str],
    baseline_value: Optional[float] = None,
    title: str = "",
    y_label: str = "",
    hover_suffix: str = "",
) -> go.Figure:
    """Vertical bar chart with an optional horizontal reference line at `baseline_value`."""
    if len(values) != len(labels):
        raise ValueError(f"len(values)={len(values)} != len(labels)={len(labels)}")
    fig = go.Figure(go.Bar(
        x=list(labels),
        y=list(values),
        hovertemplate="%{x}: %{y}" + hover_suffix + "<extra></extra>",
    ))
    if baseline_value is not None:
        fig.add_hline(
            y=baseline_value,
            line_dash="dot",
            line_color="#888",
            annotation_text=f"baseline: {baseline_value:.3f}",
            annotation_position="top right",
        )
    fig.update_layout(
        title=title,
        yaxis_title=y_label,
        margin=dict(l=40, r=20, t=50, b=40),
        height=380,
    )
    return fig


def scatter_tradeoff(
    x: Sequence[float],
    y: Sequence[float],
    labels: Sequence[str],
    x_label: str,
    y_label: str,
    title: str = "",
    color: Optional[Sequence[float]] = None,
    color_label: str = "",
) -> go.Figure:
    """Headline tradeoff scatter (e.g., x=days-to-convergence, y=CR delta).

    `color` optionally tints each point on a third dimension (e.g., Prepaid delta).
    """
    if not (len(x) == len(y) == len(labels)):
        raise ValueError("x, y, labels must be the same length")
    marker: Dict = dict(size=14, line=dict(width=1, color="white"))
    if color is not None:
        if len(color) != len(x):
            raise ValueError("color must match x length")
        marker.update(dict(
            color=list(color),
            colorscale="RdYlGn",
            cmid=0,
            showscale=True,
            colorbar=dict(title=color_label or ""),
        ))
    else:
        marker["color"] = "#1f77b4"
    fig = go.Figure(go.Scatter(
        x=list(x), y=list(y),
        mode="markers+text",
        text=list(labels),
        textposition="top center",
        marker=marker,
        hovertemplate="%{text}<br>" + x_label + ": %{x}<br>" + y_label + ": %{y}<extra></extra>",
    ))
    fig.update_layout(
        title=title,
        xaxis_title=x_label,
        yaxis_title=y_label,
        margin=dict(l=40, r=20, t=50, b=40),
        height=460,
    )
    fig.add_hline(y=0, line_dash="dot", line_color="#aaa")
    return fig


def heatmap_27cells(
    values_by_cell: Dict[Tuple[str, str, str], float],
    title: str = "",
    *,
    cmid: Optional[float] = 0.0,
    colorscale: str = "RdYlGn",
    text_by_cell: Optional[Dict[Tuple[str, str, str], str]] = None,
    z_label: str = "value",
) -> go.Figure:
    """27-cell signal-state heatmap.

    Cells are arranged as a 3 (S2) × 9 (S1 × S3) grid so each row is one S2 level
    and each column is an (S1, S3) pair. Missing cells render as NaN.
    """
    s1_order = ["L", "M", "H"]
    s2_order = ["L", "M", "H"]
    s3_order = ["L", "M", "H"]

    x_labels: List[str] = []
    for s1 in s1_order:
        for s3 in s3_order:
            x_labels.append(f"S1={s1}, S3={s3}")
    y_labels = [f"S2={s2}" for s2 in s2_order]

    z: List[List[Optional[float]]] = []
    txt: List[List[str]] = []
    for s2 in s2_order:
        row_z: List[Optional[float]] = []
        row_t: List[str] = []
        for s1 in s1_order:
            for s3 in s3_order:
                key = (s1, s2, s3)
                v = values_by_cell.get(key)
                row_z.append(v if v is not None else float("nan"))
                if text_by_cell is not None:
                    row_t.append(text_by_cell.get(key, ""))
                else:
                    row_t.append(f"{v:.3f}" if v is not None else "")
        z.append(row_z)
        txt.append(row_t)

    fig = go.Figure(go.Heatmap(
        z=z,
        x=x_labels,
        y=y_labels,
        text=txt,
        texttemplate="%{text}",
        colorscale=colorscale,
        zmid=cmid,
        hovertemplate="%{y}<br>%{x}<br>" + z_label + ": %{z}<extra></extra>",
        colorbar=dict(title=z_label),
    ))
    fig.update_layout(
        title=title,
        margin=dict(l=60, r=20, t=50, b=60),
        height=360,
        xaxis=dict(tickangle=-30),
    )
    return fig


def decision_parity_table(parity_df: pd.DataFrame) -> str:
    """Render a parity DataFrame as a self-contained HTML <table>.

    Expected columns (best-effort; missing ones are silently skipped):
    S1, S2, S3, baseline_converged_day, rule_converged_day, baseline_state,
    rule_state, baseline_winner, rule_winner, ground_truth, rule_vs_baseline.
    Numeric "converged_day" cells render as integers or "—" for None/NaN.
    """
    if parity_df is None or len(parity_df) == 0:
        return "<p><em>(no parity data)</em></p>"

    df = parity_df.copy()
    if "rule_vs_baseline" in df.columns:
        df["rule_vs_baseline"] = df["rule_vs_baseline"].fillna("—")

    def _fmt(v) -> str:
        if v is None:
            return "—"
        if isinstance(v, float) and pd.isna(v):
            return "—"
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)

    cols = list(df.columns)
    rows_html = []
    rows_html.append("<tr>" + "".join(f"<th>{c}</th>" for c in cols) + "</tr>")
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            val = r[c]
            txt = _fmt(val)
            klass = ""
            if c == "rule_vs_baseline":
                klass = {
                    "match": "ok",
                    "differ": "warn",
                    "rule_decided_baseline_did_not": "info",
                    "baseline_decided_rule_did_not": "info",
                }.get(str(val), "")
            cells.append(f"<td class=\"{klass}\">{txt}</td>")
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    return (
        "<table class=\"parity\">\n"
        + "\n".join(rows_html)
        + "\n</table>\n"
    )


def figure_to_html_chunk(fig: go.Figure) -> str:
    """Render a Plotly figure as an HTML <div>, sharing the page's Plotly bundle."""
    return fig.to_html(include_plotlyjs=False, full_html=False, default_height="auto")


_BASE_CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; max-width: 1280px; margin: 24px auto; padding: 0 16px; color: #222; }
h1 { font-size: 22px; margin: 8px 0 4px; }
h2 { font-size: 17px; margin: 28px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #eee; }
.headline { background: #f6f7f9; border-left: 4px solid #1f77b4; padding: 12px 16px; margin: 12px 0 16px; }
.headline .row { display: flex; flex-wrap: wrap; gap: 18px; }
.headline .row > div { min-width: 130px; }
.headline .label { font-size: 11px; text-transform: uppercase; color: #777; letter-spacing: 0.04em; }
.headline .value { font-size: 18px; font-weight: 600; color: #222; }
.headline .value.pos { color: #2e7d32; }
.headline .value.neg { color: #c62828; }
table.parity { border-collapse: collapse; font-size: 12px; width: 100%; }
table.parity th, table.parity td { border: 1px solid #e6e6e6; padding: 4px 8px; text-align: left; }
table.parity th { background: #fafafa; font-weight: 600; }
table.parity td.ok { background: #e8f5e9; }
table.parity td.warn { background: #fff3e0; }
table.parity td.info { background: #e3f2fd; }
table.leaderboard { border-collapse: collapse; font-size: 13px; width: 100%; }
table.leaderboard th, table.leaderboard td { border: 1px solid #e6e6e6; padding: 6px 10px; text-align: right; }
table.leaderboard th:first-child, table.leaderboard td:first-child { text-align: left; }
table.leaderboard th { background: #fafafa; font-weight: 600; }
.meta { font-size: 12px; color: #888; }
"""


def wrap_html(
    sections: Sequence[Tuple[str, str]],
    page_title: str,
    headline_html: str = "",
    footer_html: str = "",
) -> str:
    """Wrap (heading, body_html) pairs in a self-contained HTML page.

    Plotly is included once via CDN. Body chunks are rendered verbatim (so they
    can be either `figure_to_html_chunk(...)` output or raw HTML tables).
    """
    parts = [
        "<!DOCTYPE html>",
        "<html><head>",
        "<meta charset=\"utf-8\">",
        f"<title>{page_title}</title>",
        "<script src=\"https://cdn.plot.ly/plotly-2.27.0.min.js\"></script>",
        f"<style>{_BASE_CSS}</style>",
        "</head><body>",
        f"<h1>{page_title}</h1>",
    ]
    if headline_html:
        parts.append(headline_html)
    for heading, body in sections:
        if heading:
            parts.append(f"<h2>{heading}</h2>")
        parts.append(body)
    if footer_html:
        parts.append(footer_html)
    parts.append("</body></html>")
    return "\n".join(parts)


def headline_block(metrics: Sequence[Tuple[str, str, str]]) -> str:
    """Render a row of [(label, value, signed_class)] cells. signed_class is "", "pos", or "neg"."""
    cells = []
    for label, value, klass in metrics:
        klass_attr = f" {klass}" if klass else ""
        cells.append(
            f"<div><div class=\"label\">{label}</div>"
            f"<div class=\"value{klass_attr}\">{value}</div></div>"
        )
    return "<div class=\"headline\"><div class=\"row\">" + "".join(cells) + "</div></div>"
