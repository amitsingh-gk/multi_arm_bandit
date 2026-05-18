"""Archetype fidelity HTML card.

For a fitted Archetype JSON, renders a self-contained diagnostic page that
shows how well the archetype matches its source data: daily-volume +
funnel-rate empirical-vs-fitted overlays, the 27-cell joint PMF heatmap,
per-(cell, action) CR landscape for an anchor arm + the merchant-wide
CR-per-arm bar, the historical-weight density heatmap, and a small
provenance table.

Public: `render_archetype_card(archetype_path, out_path=None) -> Path`.
"""
from __future__ import annotations

import html as _html
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import plotly.graph_objects as go

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.archetype_schema import Archetype, NormalParams  # noqa: E402
from shared.paths import (  # noqa: E402
    archetype_card_path,
    variant_archetype_card_path,
)
from viz._chart_utils import (  # noqa: E402
    bar_with_baseline,
    figure_to_html_chunk,
    headline_block,
    heatmap_27cells,
    wrap_html,
)


def empirical_vs_fitted_trace(
    series: Sequence[float],
    fitted: NormalParams,
    series_label: str,
    title: str,
    y_label: str,
) -> go.Figure:
    """Markers for the empirical 14-day series + horizontal mean ± 1σ band for the fitted Normal.

    Returns a Plotly Figure. Pure-logic helper: exercised by tests directly.
    """
    days = list(range(1, len(series) + 1))
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=days,
        y=list(series),
        mode="markers+lines",
        name=series_label,
        marker=dict(size=8, color="#1f77b4"),
        line=dict(width=1, color="#1f77b4"),
        hovertemplate="day %{x}: %{y:.4f}<extra></extra>",
    ))
    mean = float(fitted.mean)
    std = float(fitted.std)
    fig.add_hline(
        y=mean,
        line_dash="solid",
        line_color="#c62828",
        annotation_text=f"fitted mean: {mean:.4f}",
        annotation_position="top right",
    )
    if std > 0:
        fig.add_hrect(
            y0=mean - std, y1=mean + std,
            fillcolor="#c62828", opacity=0.10, line_width=0,
            annotation_text=f"±1σ ({std:.4f})", annotation_position="bottom right",
        )
    fig.update_layout(
        title=title,
        xaxis_title="day in fit window",
        yaxis_title=y_label,
        margin=dict(l=40, r=20, t=50, b=40),
        height=340,
        showlegend=False,
    )
    return fig


def _format_action(action) -> str:
    a1, a2 = action
    return f"({a1},{a2})"


def _anchor_action(arch: Archetype):
    """Pick the (cell-summed-n) max action across all cells as the 'anchor' for the CR heatmap.

    Falls back to the lex-smallest non-control action if all are tied at 0.
    """
    sums: Dict = {}
    for (_cell, action), v in arch.signal_action_truth.items():
        sums[action] = sums.get(action, 0) + v.n_requests
    if not sums:
        return next(iter(arch.merchant_wide_action_truth.keys()))
    return max(sums.keys(), key=lambda a: (sums[a], -1 if a == ("control", "control") else 0))


def _cr_by_cell_for_action(arch: Archetype, action) -> Dict[Tuple[str, str, str], float]:
    out: Dict[Tuple[str, str, str], float] = {}
    for (cell, a), v in arch.signal_action_truth.items():
        if a == action:
            out[cell] = float(v.cr)
    return out


def _mean_hist_weight_by_cell(arch: Archetype) -> Dict[Tuple[str, str, str], float]:
    sums: Dict[Tuple[str, str, str], float] = {}
    counts: Dict[Tuple[str, str, str], int] = {}
    for (cell, _action), v in arch.signal_action_truth.items():
        sums[cell] = sums.get(cell, 0.0) + float(v.historical_weight)
        counts[cell] = counts.get(cell, 0) + 1
    return {c: sums[c] / counts[c] for c in sums}


def _is_variant(arch: Archetype) -> bool:
    p = arch.provenance or {}
    return p.get("fitted_from_history") is False and p.get("variant_of") is not None


def _provenance_table_html(arch: Archetype) -> str:
    """Render scalar provenance fields as a small <dl>-style HTML table. Skips list/dict values."""
    p = arch.provenance or {}
    rows: List[Tuple[str, str]] = []
    for k, v in p.items():
        if isinstance(v, (list, dict)):
            continue
        rows.append((str(k), _html.escape(str(v))))
    if not rows:
        return "<p><em>(no scalar provenance fields)</em></p>"
    body = "\n".join(
        f"<tr><th>{_html.escape(k)}</th><td>{val}</td></tr>" for k, val in rows
    )
    return (
        '<table class="leaderboard">\n'
        '<tr><th>key</th><th>value</th></tr>\n'
        f"{body}\n</table>"
    )


def _headline(arch: Archetype, name: str) -> str:
    fid = arch.fidelity_summary()
    whf = fid["weighted_historical_fraction"]
    whf_class = "pos" if whf >= 0.95 else ("neg" if whf < 0.7 else "")
    n_pairs = int(fid["n_signal_action_pairs"])
    low_w = int(fid["low_weight_pairs"])
    low_w_share = fid["low_weight_traffic_share"]
    fitted = bool((arch.provenance or {}).get("fitted_from_history", False))
    return headline_block([
        ("merchant", arch.merchant_name or "(unknown)", ""),
        ("archetype", name, ""),
        ("schema_version", arch.schema_version, ""),
        ("signal-action pairs", str(n_pairs), ""),
        ("weighted historical fraction", f"{whf:.3f}", whf_class),
        ("low-weight pairs", f"{low_w} / {n_pairs}", ""),
        ("low-weight traffic share", f"{low_w_share:.3%}", ""),
        ("fitted_from_history", str(fitted).lower(), ""),
    ])


def _default_out_path(archetype_path: Path, arch: Archetype) -> Path:
    """Pick the canonical sibling card path (archetype vs variant) for this archetype."""
    name = archetype_path.stem
    merchant_lower = archetype_path.parent.name
    if _is_variant(arch) or archetype_path.parent.name == "variants":
        if archetype_path.parent.name == "variants":
            merchant_lower = archetype_path.parent.parent.name
        return variant_archetype_card_path(REPO, merchant_lower, name)
    return archetype_card_path(REPO, merchant_lower, name)


def render_archetype_card(archetype_path: Path, out_path: Optional[Path] = None) -> Path:
    """Render a fidelity card for the archetype at archetype_path.

    If out_path is None, writes to the canonical sibling path via
    `shared.paths.archetype_card_path` (or `variant_archetype_card_path` if the
    archetype lives under a `variants/` subfolder). Returns the written path.
    """
    archetype_path = Path(archetype_path)
    arch = Archetype.from_json(archetype_path)
    name = archetype_path.stem

    if out_path is None:
        out_path = _default_out_path(archetype_path, arch)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    prov = arch.provenance or {}
    sections: List[Tuple[str, str]] = []

    # 1. Daily volume — empirical vs fitted
    totals = prov.get("empirical_daily_total", []) or []
    if totals:
        fig = empirical_vs_fitted_trace(
            totals, arch.daily_total_requests,
            series_label="empirical daily total",
            title="Daily total requests — empirical 14-day series vs fitted Normal(μ, σ)",
            y_label="requests",
        )
        sections.append((
            "1. Daily volume — empirical vs fitted",
            figure_to_html_chunk(fig),
        ))
    else:
        sections.append((
            "1. Daily volume — empirical vs fitted",
            "<p><em>(no empirical_daily_total in provenance)</em></p>",
        ))

    # 2. Funnel rates — empirical vs fitted
    p_sig = prov.get("empirical_daily_signal_population_rate", []) or []
    p_elig = prov.get("empirical_daily_eligible_rate", []) or []
    chunks: List[str] = []
    if p_sig:
        chunks.append(figure_to_html_chunk(empirical_vs_fitted_trace(
            p_sig, arch.daily_signal_population_rate,
            series_label="empirical signal-populated rate",
            title="P(signals populated | total) — empirical vs fitted Normal",
            y_label="rate",
        )))
    if p_elig:
        chunks.append(figure_to_html_chunk(empirical_vs_fitted_trace(
            p_elig, arch.daily_eligible_among_populated_rate,
            series_label="empirical eligible-among-populated rate",
            title="P(eligible | signals populated) — empirical vs fitted Normal",
            y_label="rate",
        )))
    if chunks:
        sections.append(("2. Funnel rates — empirical vs fitted", "\n".join(chunks)))
    else:
        sections.append((
            "2. Funnel rates — empirical vs fitted",
            "<p><em>(no empirical funnel series in provenance)</em></p>",
        ))

    # 3. 27-cell joint PMF heatmap (fitted)
    pmf_fig = heatmap_27cells(
        dict(arch.joint_cell_pmf),
        title="Fitted joint cell PMF (over 27 (S1, S2, S3) cells)",
        cmid=None,
        colorscale="Blues",
        z_label="probability mass",
    )
    sections.append(("3. 27-cell joint PMF (fitted)", figure_to_html_chunk(pmf_fig)))

    # 4. Per-(cell, action) CR landscape for the anchor action + merchant-wide CR/arm bar
    anchor = _anchor_action(arch)
    cr_by_cell = _cr_by_cell_for_action(arch, anchor)
    anchor_fig = heatmap_27cells(
        cr_by_cell,
        title=f"Per-cell CR for anchor action {_format_action(anchor)} "
              f"(highest-n action across cells)",
        cmid=None,
        colorscale="Viridis",
        z_label="CR",
    )
    arms = list(arch.merchant_wide_action_truth.keys())
    arm_labels = [_format_action(a) for a in arms]
    arm_crs = [float(arch.merchant_wide_action_truth[a].cr) for a in arms]
    bar_fig = bar_with_baseline(
        arm_crs, arm_labels,
        baseline_value=None,
        title="Merchant-wide CR per arm (5 arms)",
        y_label="CR",
    )
    sections.append((
        "4. Per-(cell, action) CR landscape",
        figure_to_html_chunk(anchor_fig) + "\n" + figure_to_html_chunk(bar_fig),
    ))

    # 5. Historical-weight distribution
    weight_by_cell = _mean_hist_weight_by_cell(arch)
    weight_fig = heatmap_27cells(
        weight_by_cell,
        title="Mean historical_weight per cell (avg over 5 arms)",
        cmid=0.5,
        colorscale="RdYlGn",
        z_label="mean weight",
    )
    sections.append(("5. Historical-weight distribution", figure_to_html_chunk(weight_fig)))

    # 6. Provenance table (scalar fields only)
    sections.append(("6. Provenance", _provenance_table_html(arch)))

    page_title = f"Archetype fidelity card — {arch.merchant_name} / {name}"
    headline_html = _headline(arch, name)
    page = wrap_html(sections, page_title=page_title, headline_html=headline_html)
    out_path.write_text(page)
    return out_path
