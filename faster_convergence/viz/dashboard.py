"""Single curated dashboard for one merchant — the only HTML page that matters.

Four sections, each one chart or two. Designed to be walked through with a
non-technical reader without explaining 30 cards.

  1. Archetype Fidelity         — does synthetic data look like the real merchant?
  2. Simulation vs Production   — does V1 on simulated data make the same decisions
                                  it made on real data?
  3a. Convergence Similarity    — per signal-combination cell, do the strategies
                                  agree on the winner across variants?
  3b. Performance vs V1         — projected ΔCR_pp per (rule × variant), plus
                                  mean days to converge.

Writes:
  runs/<m_lower>/dashboard.html                              — stable path
  runs/<m_lower>/dashboards/<date>_run_<NN>/dashboard.html   — timestamped archive

Both files have identical contents.
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.archetype_schema import Archetype  # noqa: E402
from shared.merchant_config import load_merchant_config  # noqa: E402
from shared.paths import RUN_NAME_PATTERN, archetype_path, next_run_name  # noqa: E402
from shared.sizes import SIZES, DEFAULT_SIZE  # noqa: E402
from viz._chart_utils import (  # noqa: E402
    CELLS_27,
    figure_to_html_chunk,
    headline_block,
    heatmap_27cells,
    wrap_html,
)
from viz._rank_utils import (  # noqa: E402
    STRATEGIES_WITH_BASELINE,
    V1_BASELINE,
    metric_label,
    per_merchant_size_ranks,
    projected_delta_col,
)


STRATEGIES = ["baseline", "hard_stop", "hard_stop_15d", "hard_stop_7d", "hard_stop_3d", "traffic_convergence", "long_tail_projection"]
RULES_ONLY = STRATEGIES[1:]
# Order in which size panes render. "native" is each merchant's own fitted μ
# (sentinel for no rescaling — see shared/sizes.py:NATIVE_SIZE). Earlier code
# called this tier "medium" because TMC's native ≈ 6,500 = medium target, but
# that label was misleading for merchants whose native μ is far from 6,500.
SIZE_ORDER = ["small", "native", "large"]
# In Section 3a, rule cells are colored match/mismatch vs the baseline winner.
# The baseline column itself is shown as a neutral reference (no match coloring).
SIM_REFERENCE_COLS = RULES_ONLY


# ---------- data loaders ----------

def _latest_run_dir(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cands = sorted(p for p in parent.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name))
    return cands[-1] if cands else None


def _latest_summary_csv(summary_root: Path, filename: str) -> Optional[Path]:
    if not summary_root.exists():
        return None
    cands = sorted(
        p / filename for p in summary_root.iterdir()
        if p.is_dir() and RUN_NAME_PATTERN.match(p.name) and (p / filename).exists()
    )
    return cands[-1] if cands else None


def _size_summary_root(m_lower: str, size: str) -> Path:
    """`native` reads the legacy path (no sizes/ prefix — written by --size native);
    small/large nest under sizes/<size>/."""
    if size == "native":
        return REPO / "runs" / m_lower / "variants" / "_summary"
    return REPO / "runs" / m_lower / "sizes" / size / "variants" / "_summary"


def _load_size_dfs(m_lower: str) -> Dict[str, Dict[str, Optional[pd.DataFrame]]]:
    """For each size present on disk, return {'sim': df-or-None, 'net': df-or-None}."""
    out: Dict[str, Dict[str, Optional[pd.DataFrame]]] = {}
    for size in SIZE_ORDER:
        root = _size_summary_root(m_lower, size)
        sim_csv = _latest_summary_csv(root, "convergence_similarity.csv")
        net_csv = _latest_summary_csv(root, "net_outcome.csv")
        if sim_csv is None and net_csv is None:
            continue
        out[size] = {
            "sim": pd.read_csv(sim_csv) if sim_csv else None,
            "net": pd.read_csv(net_csv) if net_csv else None,
            "sim_csv": sim_csv,
            "net_csv": net_csv,
        }
    return out


def _size_toggle_html(group_id: str, available_sizes: List[str], default: str) -> str:
    """Render a [small | native | large] button row that toggles visibility of size-tagged divs.

    Divs to be toggled must have class `size-pane-<group_id>` and a data-size attribute.
    Default-visible size is shown; others hidden via inline style.
    """
    btns = []
    for s in SIZE_ORDER:
        if s not in available_sizes:
            btns.append(f'<button class="sz-btn" disabled title="no data for {s}">{s}</button>')
        else:
            active = " active" if s == default else ""
            btns.append(
                f'<button class="sz-btn{active}" data-size="{s}" '
                f"onclick=\"_szToggle('{group_id}', '{s}', this)\">{s}</button>"
            )
    return (
        f'<div class="sz-toggle" data-group="{group_id}">'
        '<span class="sz-label">size:</span>'
        + "".join(btns) +
        "</div>"
    )


_SIZE_TOGGLE_JS = """
<script>
function _szToggle(groupId, size, btn) {
  var panes = document.querySelectorAll('.size-pane-' + groupId);
  for (var i = 0; i < panes.length; i++) {
    panes[i].style.display = (panes[i].getAttribute('data-size') === size) ? '' : 'none';
  }
  var btns = btn.parentNode.querySelectorAll('.sz-btn');
  for (var j = 0; j < btns.length; j++) { btns[j].classList.remove('active'); }
  btn.classList.add('active');
}
</script>
"""


# ---------- section 1: archetype fidelity ----------

def _daily_volume_chart(archetype: Archetype, baseline_run_dir: Optional[Path] = None) -> go.Figure:
    """Empirical request volume (full prod window in archetype provenance) + simulated baseline-run
    daily volume vs fitted Normal(μ, σ) band. Length adapts to whatever each merchant has."""
    empirical = archetype.provenance.get("empirical_daily_total") or []
    n_emp = len(empirical)
    mu = archetype.daily_total_requests.mean
    sigma = archetype.daily_total_requests.std
    emp_days = list(range(1, n_emp + 1))

    simulated: List[float] = []
    if baseline_run_dir is not None:
        ds_path = baseline_run_dir / "daily_summary.csv"
        if ds_path.exists():
            ds = pd.read_csv(ds_path)
            if "total" in ds.columns:
                simulated = [float(v) for v in ds["total"].tolist()]
    # Truncate sim to the empirical window so the eye is comparing the same N days.
    if emp_days and simulated:
        simulated = simulated[: n_emp]
    sim_days = list(range(1, len(simulated) + 1))

    fig = go.Figure()
    max_x = max(n_emp, len(sim_days), 1)
    fig.add_hrect(
        y0=mu - 2 * sigma, y1=mu + 2 * sigma,
        line_width=0, fillcolor="rgba(31, 119, 180, 0.06)",
        annotation_text="fitted μ ± 2σ (≈95% of draws)", annotation_position="top right",
    )
    fig.add_hrect(
        y0=mu - sigma, y1=mu + sigma,
        line_width=0, fillcolor="rgba(31, 119, 180, 0.12)",
        annotation_text="fitted μ ± 1σ (≈68% of draws)", annotation_position="top left",
    )
    fig.add_hline(y=mu, line_dash="dot", line_color="#1f77b4",
                  annotation_text=f"μ = {mu:.0f}", annotation_position="bottom left")
    if emp_days:
        fig.add_trace(go.Scatter(
            x=emp_days, y=empirical,
            mode="markers+lines",
            marker=dict(size=8, color="#222"),
            line=dict(width=1, color="#888"),
            name=f"empirical (prod {n_emp}d)",
            hovertemplate="day %{x}: %{y:.0f} requests<extra>empirical</extra>",
        ))
    if sim_days:
        fig.add_trace(go.Scatter(
            x=sim_days, y=simulated,
            mode="lines",
            line=dict(width=1.5, color="#d62728"),
            name=f"simulated (first {len(sim_days)}d of baseline run)",
            hovertemplate="day %{x}: %{y:.0f} requests<extra>simulated</extra>",
        ))
    fig.update_layout(
        title=f"Daily request volume — empirical (dots, {n_emp}d) + simulated (red) vs fitted Normal band",
        xaxis=dict(title="day", range=[0.5, max_x + 0.5]),
        yaxis_title="requests",
        margin=dict(l=50, r=20, t=50, b=40),
        height=320,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=-0.25, xanchor="left", x=0),
    )
    return fig


def _historical_weight_heatmap(archetype: Archetype) -> go.Figure:
    """Per-cell mean historical_weight across the 5 arms. Green = grounded in real data."""
    weight_by_cell: Dict[Tuple[str, str, str], float] = {}
    counts: Dict[Tuple[str, str, str], int] = {}
    for (cell, _action), truth in archetype.signal_action_truth.items():
        weight_by_cell[cell] = weight_by_cell.get(cell, 0.0) + truth.historical_weight
        counts[cell] = counts.get(cell, 0) + 1
    for cell in weight_by_cell:
        weight_by_cell[cell] /= max(counts[cell], 1)
    text_by_cell = {c: f"{v:.2f}" for c, v in weight_by_cell.items()}
    fig = heatmap_27cells(
        values_by_cell=weight_by_cell,
        title="Cell-level data backing — mean historical_weight across arms (1.0 = fully observed)",
        cmid=0.5,
        text_by_cell=text_by_cell,
        z_label="historical_weight",
    )
    return fig


def _archetype_section(archetype: Archetype, baseline_run_dir: Optional[Path] = None) -> Tuple[str, List[Tuple[str, str]]]:
    fid = archetype.fidelity_summary()
    headline = headline_block([
        ("weighted fidelity", f"{fid['weighted_historical_fraction']:.1%}",
         "pos" if fid["weighted_historical_fraction"] >= 0.8 else
         "neg" if fid["weighted_historical_fraction"] < 0.5 else ""),
        ("low-weight pairs", f"{fid['low_weight_pairs']}/{fid['n_signal_action_pairs']}", ""),
        ("low-weight traffic share", f"{fid['low_weight_traffic_share']:.1%}", ""),
        ("fitted from history",
         "yes" if archetype.provenance.get("fitted_from_history", True) else "no", ""),
    ])
    sections = [
        ("",
         "<p>How well does our synthetic data resemble the real merchant? "
         "<strong>Weighted fidelity</strong> is the request-weighted fraction of "
         "(cell, arm) pairs grounded in real observations vs merchant-wide fallback. "
         "If this drops below 80%, treat downstream conclusions with caution.</p>"),
        ("Daily request volume — empirical, simulated, vs fitted",
         figure_to_html_chunk(_daily_volume_chart(archetype, baseline_run_dir))),
        ("Per-cell data backing",
         "<p class='caption'>Green cells are grounded in real per-cell observations; red cells fall back to merchant-wide CR. Long-tail cells (low traffic share) tend to have less backing — keep that in mind when interpreting Sections 2 & 3.</p>"
         + figure_to_html_chunk(_historical_weight_heatmap(archetype))),
    ]
    return headline, sections


# ---------- section 2: sim vs prod ----------

def _sim_vs_prod_heatmap(comparison_df: pd.DataFrame) -> go.Figure:
    """27-cell heatmap of (CR_sim - CR_prod) in pp."""
    per_cell = comparison_df[comparison_df["table"] == "per_cell"]
    delta_by_cell: Dict[Tuple[str, str, str], float] = {}
    text_by_cell: Dict[Tuple[str, str, str], str] = {}
    for _, row in per_cell.iterrows():
        cell = (str(row["S1"]), str(row["S2"]), str(row["S3"]))
        delta = float(row["CR_delta"])
        delta_by_cell[cell] = delta * 100  # pp
        text_by_cell[cell] = f"{delta * 100:+.2f}pp"
    return heatmap_27cells(
        values_by_cell=delta_by_cell,
        title="ΔCR per cell — sim minus prod (pp). Center band = ±0",
        cmid=0.0,
        text_by_cell=text_by_cell,
        z_label="ΔCR (pp)",
    )


def _decision_parity_summary(comparison_df: pd.DataFrame) -> Dict[str, Any]:
    dp = comparison_df[comparison_df["table"] == "decision_parity"]
    if dp.empty:
        return {"both_converged": 0, "state_match": 0, "winner_match": 0, "n_total": 0}
    n_total = len(dp)
    both_converged = int(((dp["prod_state"] != "in_progress") & (dp["sim_state"] != "in_progress")).sum())
    both_idx = dp[(dp["prod_state"] != "in_progress") & (dp["sim_state"] != "in_progress")]
    state_match = int((both_idx["state_match"].astype(str).str.lower() == "true").sum()) if len(both_idx) else 0
    winner_match = int((both_idx["winner_match"].astype(str).str.lower() == "true").sum()) if len(both_idx) else 0
    return {
        "both_converged": both_converged,
        "state_match": state_match,
        "winner_match": winner_match,
        "n_total": n_total,
    }


def _simulation_section(baseline_run_dir: Path) -> Tuple[str, List[Tuple[str, str]]]:
    comp_path = baseline_run_dir / "comparison_to_prod.csv"
    if not comp_path.exists():
        empty_headline = headline_block([("status", "no comparison_to_prod.csv", "neg")])
        return empty_headline, [("", f"<p><em>{comp_path} missing.</em></p>")]

    df = pd.read_csv(comp_path)
    overall = df[df["table"] == "overall"]
    overall_pass = bool(overall["pass"].all())
    cr_row = overall[overall["metric"] == "aggregate_CR"].iloc[0] if len(overall) else None
    prep_row = overall[overall["metric"] == "aggregate_Prepaid_rate"].iloc[0] if len(overall) else None
    ctrl_row = overall[overall["metric"] == "control_traffic_share"].iloc[0] if len(overall) else None
    cr_delta_pp = float(cr_row["delta"]) * 100 if cr_row is not None else 0.0
    prep_delta_pp = float(prep_row["delta"]) * 100 if prep_row is not None else 0.0

    parity = _decision_parity_summary(df)

    badge_klass = "pos" if overall_pass else "neg"
    headline = headline_block([
        ("overall PASS", "YES" if overall_pass else "NO", badge_klass),
        ("ΔCR (sim − prod)", f"{cr_delta_pp:+.3f}pp", "pos" if abs(cr_delta_pp) <= 2.0 else "neg"),
        ("ΔPrepaid (sim − prod)", f"{prep_delta_pp:+.3f}pp", "pos" if abs(prep_delta_pp) <= 2.0 else "neg"),
        ("cells converged in both", f"{parity['both_converged']}/{parity['n_total']}", ""),
        ("winner match among both",
         f"{parity['winner_match']}/{parity['both_converged']}" if parity['both_converged'] else "—",
         ""),
    ])

    sections: List[Tuple[str, str]] = []
    sections.append((
        "",
        "<p>Does V1 — running on our simulated TMC data — produce the same decisions it produced on real TMC data? "
        "Aggregate fidelity (top numbers) tells us the simulated funnel matches; "
        "<strong>decision parity</strong> tells us V1's per-cell decisions match. "
        "The heatmap shows per-cell ΔCR — small everywhere is what we want.</p>"
    ))
    sections.append((
        "ΔCR sim − prod, per cell",
        figure_to_html_chunk(_sim_vs_prod_heatmap(df)),
    ))
    return headline, sections


# ---------- section 3 (top): rule × size leaderboard ----------

def _rule_size_leaderboard(
    size_dfs: Dict[str, Dict[str, Optional[pd.DataFrame]]],
) -> str:
    """Rules × sizes leaderboard. Each cell shows mean projected ΔCR_pp at convergence,
    mean days-to-terminate, and the rule's overlap % with V1 across the size's
    variants. The deciding view for size-conditioned shipping."""
    sizes = [s for s in SIZE_ORDER if s in size_dfs and size_dfs[s].get("net") is not None]
    if not sizes:
        return "<p class=\"caption\">No per-size data yet.</p>"

    def _size_target_label(s: str) -> str:
        # `native` is a sentinel (SIZES["native"]=0.0): the merchant's own fitted μ,
        # which varies across merchants. Other sizes have a fixed target volume.
        if s == "native":
            return "merchant's own μ (1× scale)"
        return f"target {int(SIZES[s])} req/day"

    # Per-(rule, size) overlap with V1 from each size's convergence_similarity.csv.
    overlap_by_size_rule: Dict[str, Dict[str, Tuple[int, int]]] = {}
    for s in sizes:
        sim_df = size_dfs[s].get("sim")
        per_rule: Dict[str, Tuple[int, int]] = {}
        if sim_df is not None and not sim_df.empty and "baseline" in sim_df.columns:
            for rule_name in RULES_ONLY:
                if rule_name not in sim_df.columns:
                    continue
                mask = (sim_df["baseline"] != "in_progress") & (sim_df[rule_name] != "in_progress")
                both = sim_df[mask]
                n_both = len(both)
                n_match = int((both[rule_name] == both["baseline"]).sum()) if n_both else 0
                per_rule[rule_name] = (n_match, n_both)
        overlap_by_size_rule[s] = per_rule

    rows_html = []
    rows_html.append('<table class="sim-tbl size-lb">')
    head = '<tr><th>rule</th>' + "".join(
        f'<th>{s}<br><span class="lb-target">{_size_target_label(s)}</span></th>'
        for s in sizes
    ) + '</tr>'
    rows_html.append(head)

    for rule in RULES_ONLY:
        cells = [f'<td class="rule-name">{rule}</td>']
        for size in sizes:
            df = size_dfs[size]["net"]
            sub = df[df["strategy"] == rule]
            if sub.empty:
                cells.append('<td class="inprog">—</td>')
                continue
            mean_dcr = float(sub["ΔCR_pp"].mean())
            days_col = "termination_day" if "termination_day" in sub.columns else "days_run"
            mean_days = float(sub[days_col].fillna(sub.get("days_run", 0)).mean()) if days_col in sub.columns else float("nan")
            klass = "match" if mean_dcr > 0 else ("mismatch" if mean_dcr < -0.05 else "")
            m, n = overlap_by_size_rule.get(size, {}).get(rule, (0, 0))
            overlap_txt = f"{(100.0 * m / n):.0f}% overlap" if n else "— overlap"
            cells.append(
                f'<td class="{klass}">'
                f'<strong>{mean_dcr:+.3f}pp</strong>'
                f'<br><span class="tag">{mean_days:.1f}d mean</span>'
                f'<br><span class="tag">{overlap_txt}</span>'
                f'</td>'
            )
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    rows_html.append("</table>")

    caption = (
        '<p class="caption">'
        'Each cell: mean projected ΔCR_pp (rule\'s converged-day CR − V1 baseline\'s '
        'converged-day CR, within-variant), mean days-to-terminate, and overlap with V1 '
        '(fraction of cells where the rule and V1 picked the same winner). Green = rule '
        'beats V1 on average; red = rule loses ≥0.05pp; blank = within noise. The Δ does '
        '<em>not</em> bake in experimental cost — it\'s a head-to-head of what each side '
        'would ship at its own convergence day. '
        '<strong>The deciding view for size-conditioned rule shipping.</strong>'
        '</p>'
    )
    return caption + "".join(rows_html)


# ---------- section 3 (bottom): rule-rank matrix (per-merchant) ----------

def _per_merchant_rule_aggs(
    net_df: pd.DataFrame,
    sim_df: Optional[pd.DataFrame],
    optimizing_metric: str,
) -> pd.DataFrame:
    """Per-rule mean across this merchant's variants for one size.

    Reads the merchant's optimising-metric ΔPP columns from `net_outcome.csv`
    (e.g. `ΔCR_pp` for a CR-optimising merchant, `ΔPrepaid_pp` for a
    prepaid-optimising merchant). Rank-driving column is `projected_pp` — the
    convergence-day Δ in the optimising metric (rule's post-convergence
    steady-state CR vs V1's post-convergence steady-state CR), with no
    experimental-cost amortization.
    """
    if net_df is None or net_df.empty:
        return pd.DataFrame()
    proj_col = projected_delta_col(optimizing_metric)
    if proj_col not in net_df.columns:
        return pd.DataFrame()
    rules = net_df[net_df["strategy"] != "baseline"].dropna(subset=[proj_col])
    if rules.empty:
        return pd.DataFrame()
    # Per-rule overlap with V1 baseline from this merchant's sim_df.
    overlap: Dict[str, Tuple[int, int]] = {}
    if sim_df is not None and not sim_df.empty and "baseline" in sim_df.columns:
        for rule_name in RULES_ONLY:
            if rule_name not in sim_df.columns:
                continue
            mask = (sim_df["baseline"] != "in_progress") & (sim_df[rule_name] != "in_progress")
            both = sim_df[mask]
            n_both = len(both)
            n_match = int((both[rule_name] == both["baseline"]).sum()) if n_both else 0
            overlap[rule_name] = (n_match, n_both)
    rows = []
    for rule_name, sub in rules.groupby("strategy"):
        days = sub["termination_day"].fillna(sub["days_run"]).astype(float)
        om = overlap.get(str(rule_name), (0, 0))
        rows.append({
            "rule": str(rule_name),
            "projected_pp": float(sub[proj_col].mean()),
            "days": float(days.mean()),
            "overlap_match": om[0],
            "overlap_n": om[1],
        })
    df = pd.DataFrame(rows)
    return df.sort_values("projected_pp", ascending=False, na_position="last").reset_index(drop=True)


def _rule_rank_matrix_html(
    size_dfs: Dict[str, Dict[str, Optional[pd.DataFrame]]],
    optimizing_metric: str,
) -> str:
    """Strategies × sizes matrix for ONE merchant. 7 rows: 6 rules + v1_baseline.

    v1_baseline (no-rule, V1's own convergence) is included as a strategy at
    Δ{Opt} = 0pp by construction — the reference. Anything ranked below
    v1_baseline at a given size lost to doing nothing post-convergence.
    Ranks are **fractional** within each size (ties get the average ordinal,
    e.g. a 3-way tie at the top → all rank 2.0). Rows are ordered by mean
    fractional rank across the sizes that have data; ties broken by the
    `STRATEGIES_WITH_BASELINE` listing.

    Ranking column is **projected Δ in the merchant's optimising metric** —
    the post-convergence steady-state delta (rule's converged-day CR minus V1
    baseline's converged-day CR), with no experimental-cost amortization. A
    rule that exits on day 3 with bad picks ranks worse than V1 even though
    it terminated earlier; the comparison is "what would you ship?" only.

    A trailing "Overlap with V1" column shows the per-strategy fraction of
    cells where the rule's converged winner matched V1 baseline's winner
    (aggregated across sizes). Useful sanity check: a rule with high overlap
    is mostly rubberstamping V1; very low overlap means it's making different
    bets — the projected Δ tells you whether those bets paid off.
    """
    sizes = [s for s in SIZE_ORDER if s in size_dfs and size_dfs[s].get("net") is not None]
    if not sizes:
        return "<p class='caption'><em>No per-size net_outcome data on disk.</em></p>"

    # Per-size aggregations: rule → projected_pp (mean across this merchant's variants).
    per_size_rules: Dict[str, pd.DataFrame] = {
        s: _per_merchant_rule_aggs(size_dfs[s]["net"], size_dfs[s].get("sim"), optimizing_metric)
        for s in sizes
    }
    # Build {strategy: {size: (rank, projected_pp)}} including v1_baseline at 0pp.
    strategy_view: Dict[str, Dict[str, Tuple[float, float]]] = {}
    # Per-strategy overlap totals across the sizes that contributed (so the
    # "Overlap with V1" column averages over a consistent set of decisions).
    overlap_totals: Dict[str, Tuple[int, int]] = {}
    for s in sizes:
        df = per_size_rules[s]
        if df.empty:
            continue
        projected_by_strategy: Dict[str, float] = {}
        for _, row in df.iterrows():
            pp = row["projected_pp"]
            if pd.isna(pp):
                continue
            projected_by_strategy[str(row["rule"])] = float(pp)
            m, n = int(row.get("overlap_match", 0)), int(row.get("overlap_n", 0))
            if n:
                acc_m, acc_n = overlap_totals.get(str(row["rule"]), (0, 0))
                overlap_totals[str(row["rule"])] = (acc_m + m, acc_n + n)
        if not projected_by_strategy:
            continue
        # per_merchant_size_ranks injects v1_baseline at 0.0 and fractional-ranks all 7.
        ranks = per_merchant_size_ranks(projected_by_strategy)
        for strat, rank in ranks.items():
            pp = 0.0 if strat == V1_BASELINE else projected_by_strategy.get(strat, 0.0)
            strategy_view.setdefault(strat, {})[s] = (rank, pp)

    # Order strategies by mean rank across sizes; tie-break by canonical listing.
    pref_index = {s: i for i, s in enumerate(STRATEGIES_WITH_BASELINE)}

    def mean_rank(strat: str) -> Tuple[float, int]:
        ranks = [v[0] for v in strategy_view.get(strat, {}).values()]
        avg = sum(ranks) / len(ranks) if ranks else 999.0
        return (avg, pref_index.get(strat, 999))

    ordered = sorted(strategy_view.keys(), key=mean_rank)

    def fmt_cell(cell: Optional[Tuple[float, float]]) -> str:
        if cell is None:
            return '<td class="inprog">—</td>'
        rank, pp = cell
        klass = "match" if pp > 0 else ("mismatch" if pp < 0 else "")
        rank_txt = f"#{int(rank)}" if float(rank).is_integer() else f"#{rank:.1f}"
        return (
            f'<td class="{klass}"><strong>{rank_txt}</strong>'
            f'<br><span class="tag">{pp:+.3f}pp</span></td>'
        )

    def mean_rank_label(strat: str) -> str:
        ranks = [v[0] for v in strategy_view.get(strat, {}).values()]
        if not ranks:
            return "—"
        avg = sum(ranks) / len(ranks)
        return f"{avg:.2f}"

    def overlap_cell(strat: str) -> str:
        if strat == V1_BASELINE:
            return '<td class="rule-name"><em>— (V1 itself)</em></td>'
        m, n = overlap_totals.get(strat, (0, 0))
        if not n:
            return '<td class="inprog">—</td>'
        pct = 100.0 * m / n
        return (
            f'<td class="rule-name"><strong>{pct:.1f}%</strong>'
            f'<br><span class="tag">{m}/{n}</span></td>'
        )

    rows_html = ['<table class="sim-tbl size-lb">']
    head = (
        '<tr><th>strategy</th>'
        + "".join(f"<th>{s}</th>" for s in sizes)
        + '<th>mean rank</th>'
        + '<th>overlap with V1</th>'
        + '</tr>'
    )
    rows_html.append(head)
    for strat in ordered:
        is_baseline = strat == V1_BASELINE
        row_cls = ' class="v1-baseline-row"' if is_baseline else ""
        label = "<strong>v1_baseline (no rule)</strong>" if is_baseline else strat
        cells = [f'<td class="rule-name">{label}</td>']
        for s in sizes:
            cells.append(fmt_cell(strategy_view.get(strat, {}).get(s)))
        cells.append(f'<td class="rule-name"><strong>{mean_rank_label(strat)}</strong></td>')
        cells.append(overlap_cell(strat))
        rows_html.append(f"<tr{row_cls}>" + "".join(cells) + "</tr>")
    rows_html.append("</table>")

    label = metric_label(optimizing_metric)
    caption = (
        '<p class="caption">'
        f'Each strategy\'s <strong>fractional rank</strong> (1 = best by projected Δ{label} at convergence) '
        f'at each size for this merchant. Optimising metric = <code>{optimizing_metric}</code>. The 7th strategy '
        f'is <code>v1_baseline</code> — V1\'s own convergence with no extra rule, Δ{label} = 0pp by definition. '
        f'Anything ranked <em>below</em> v1_baseline lost to doing nothing on the post-convergence picks alone. '
        f'Δ{label} is the rule\'s converged-day projected {label} minus V1\'s converged-day projected {label}, '
        f'<em>not</em> weighted by experimental cost — if a rule\'s {label} after 3 days is 30% and V1\'s {label} '
        'after 90 days is 32%, we compare those two numbers directly. The <strong>Overlap with V1</strong> column '
        'is the fraction of cells where the rule and V1 picked the same winner (aggregated across sizes) — a high '
        'overlap means the rule is mostly rubberstamping V1, low overlap means it\'s making different bets. '
        'Ties get fractional ranks (e.g. a 3-way tie at the top → all rank 2.0).'
        '</p>'
    )
    return caption + "".join(rows_html)


# ---------- section 3a: convergence similarity by cell ----------

def _modal(values: List[str]) -> Tuple[str, int, int]:
    """Most-frequent value + its count + total count. Ties broken by first-seen."""
    if not values:
        return ("—", 0, 0)
    counts: Dict[str, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    best = max(counts.items(), key=lambda kv: kv[1])
    return (best[0], best[1], len(values))


def _is_truthy(v: Any) -> bool:
    """Tolerant truthiness for boolean-ish CSV cells (True/False/true/1/0/yes/no)."""
    if isinstance(v, bool):
        return v
    if pd.isna(v):
        return False
    s = str(v).strip().lower()
    return s in {"true", "1", "yes", "y", "t"}


def _per_variant_cell_table(sim_df: pd.DataFrame, variant: str) -> str:
    """HTML table: 27 cells × (S1, S2, S3, baseline, 3 rules) for ONE variant.

    The baseline column is shown as a neutral reference. Rule cells are colored
    match/mismatch vs the baseline winner (not vs ground truth). If the
    corresponding `<strategy>_projected` flag is True, a dagger (†) suffix marks
    the cell and the `.projected` CSS class is applied (lighter / italic font).
    """
    sub = sim_df[sim_df["variant"] == variant].copy()
    by_cell: Dict[Tuple[str, str, str], pd.Series] = {}
    for _, row in sub.iterrows():
        by_cell[(str(row["S1"]), str(row["S2"]), str(row["S3"]))] = row

    # Similarity summary: for each rule, count matches / mismatches / in_progress
    # / baseline-undecided (no comparison possible) against the baseline winner.
    sim_counts: Dict[str, Dict[str, int]] = {
        s: {"match": 0, "mismatch": 0, "inprog": 0, "no_ref": 0} for s in SIM_REFERENCE_COLS
    }
    n_cells_seen = 0
    for cell in CELLS_27:
        row = by_cell.get(cell)
        if row is None:
            continue
        n_cells_seen += 1
        base_w = str(row.get("baseline", "—"))
        for strat in SIM_REFERENCE_COLS:
            w = str(row.get(strat, "—"))
            if w == "in_progress":
                sim_counts[strat]["inprog"] += 1
            elif base_w == "in_progress":
                sim_counts[strat]["no_ref"] += 1
            elif w == base_w:
                sim_counts[strat]["match"] += 1
            else:
                sim_counts[strat]["mismatch"] += 1

    rows_html: List[str] = []
    for cell in CELLS_27:
        row = by_cell.get(cell)
        if row is None:
            rows_html.append(
                "<tr>"
                f"<td>{cell[0]}</td><td>{cell[1]}</td><td>{cell[2]}</td>"
                '<td class="ref">—</td>'
                + "".join('<td class="inprog">—</td>' for _ in SIM_REFERENCE_COLS)
                + "</tr>"
            )
            continue

        baseline_winner = str(row.get("baseline", "—"))
        baseline_projected = _is_truthy(row.get("baseline_projected", False))
        baseline_display = baseline_winner
        baseline_klass = "ref"
        if baseline_winner == "in_progress":
            baseline_klass = "inprog"
        if baseline_projected:
            baseline_klass += " projected"
            baseline_display = f"{baseline_winner} <span class=\"dag\">&dagger;</span>"

        cell_cells = [
            f"<td>{cell[0]}</td><td>{cell[1]}</td><td>{cell[2]}</td>",
            f'<td class="{baseline_klass}">{baseline_display}</td>',
        ]
        for strat in SIM_REFERENCE_COLS:
            winner = str(row.get(strat, "—"))
            projected = _is_truthy(row.get(f"{strat}_projected", False))
            if winner == "in_progress":
                klass = "inprog"
            elif baseline_winner == "in_progress":
                # Baseline didn't decide → rule's pick can't be match/mismatch vs it.
                klass = "ref"
            elif winner == baseline_winner:
                klass = "match"
            else:
                klass = "mismatch"
            if projected:
                klass += " projected"
                display = f"{winner} <span class=\"dag\">&dagger;</span>"
            else:
                display = winner
            cell_cells.append(f'<td class="{klass}">{display}</td>')
        rows_html.append("<tr>" + "".join(cell_cells) + "</tr>")

    head = (
        "<tr>"
        "<th>S1</th><th>S2</th><th>S3</th>"
        "<th>baseline (V1)</th>"
        + "".join(f"<th>{s}</th>" for s in SIM_REFERENCE_COLS)
        + "</tr>"
    )
    table = (
        f'<table class="action-tbl"><thead>{head}</thead><tbody>'
        + "".join(rows_html)
        + "</tbody></table>"
    )
    # Build the similarity matrix: rows = rules, cols = match / mismatch /
    # in_progress / baseline-undecided / similarity%. Shown directly under the
    # variant heading so the eye can read it before scanning the 27-cell grid.
    sim_head = (
        "<tr>"
        "<th>rule</th>"
        "<th>match vs baseline</th>"
        "<th>mismatch</th>"
        "<th>rule in_progress</th>"
        "<th>baseline undecided</th>"
        "<th>similarity %</th>"
        "</tr>"
    )
    sim_rows: List[str] = []
    for strat in SIM_REFERENCE_COLS:
        c = sim_counts[strat]
        comparable = c["match"] + c["mismatch"]
        pct = f"{(100 * c['match'] / comparable):.0f}%" if comparable else "—"
        sim_rows.append(
            "<tr>"
            f"<td class='rule-name'>{strat}</td>"
            f"<td class='match'>{c['match']}/{n_cells_seen}</td>"
            f"<td class='mismatch'>{c['mismatch']}</td>"
            f"<td class='inprog'>{c['inprog']}</td>"
            f"<td class='inprog'>{c['no_ref']}</td>"
            f"<td><strong>{pct}</strong></td>"
            "</tr>"
        )
    sim_table = (
        '<table class="sim-tbl"><thead>' + sim_head + "</thead><tbody>"
        + "".join(sim_rows)
        + "</tbody></table>"
    )
    return f'<h4 class="variant-h">{variant}</h4>' + sim_table + table


def _per_variant_tables(sim_df: pd.DataFrame) -> str:
    """Render one cell table per variant, stacked vertically, with a shared intro paragraph."""
    intro = (
        '<p class="caption">'
        "Each row = one signal-combination cell. Each table = one variant. "
        "The <strong>baseline (V1)</strong> column is the reference; each rule cell is colored vs it. "
        '<span class="legend match">green</span> = rule agrees with baseline; '
        '<span class="legend mismatch">red</span> = rule disagrees with baseline; '
        '<span class="legend inprog">gray</span> = in_progress at run end (or baseline undecided, so no comparison). '
        "A dagger (&dagger;) flag means the winner was projected (V1 didn't naturally converge in time)."
        "</p>"
    )
    variants = sorted(sim_df["variant"].dropna().unique().tolist()) if len(sim_df) else []
    if not variants:
        return intro + '<p><em>No variants in convergence_similarity.csv.</em></p>'
    return intro + "".join(_per_variant_cell_table(sim_df, v) for v in variants)


def _similarity_section(sim_df: pd.DataFrame) -> Tuple[str, List[Tuple[str, str]]]:
    n_variants = sim_df["variant"].nunique()
    full_agree = int(sim_df["full_agreement"].sum()) if len(sim_df) else 0
    total = len(sim_df) if len(sim_df) else 0

    headline = headline_block([
        ("variants compared", str(n_variants), ""),
        ("full-agreement cells", f"{full_agree}/{total}", ""),
    ])
    sections = [
        ("",
         "<p>For each signal combination (one of 27 cells), what action did each convergence rule pick compared to V1 baseline? "
         f"One table per variant ({n_variants} total). The baseline column is the reference; "
         "rule cells turn green when they match the baseline pick and red when they diverge.</p>"),
        ("",
         _per_variant_tables(sim_df)),
    ]
    return headline, sections


# ---------- section 3b: performance vs v1 ----------

def _performance_heatmap(net_df: pd.DataFrame) -> go.Figure:
    """3 rules × N variants, projected ΔCR_pp vs each variant's V1 baseline."""
    rules = net_df[net_df["strategy"] != "baseline"]
    variants = sorted(rules["variant"].unique())
    pivot = rules.pivot(index="strategy", columns="variant", values="ΔCR_pp").reindex(
        index=RULES_ONLY, columns=variants
    )
    z = pivot.values.tolist()
    text = [[f"{v:+.3f}" if pd.notna(v) else "—" for v in row] for row in z]
    fig = go.Figure(go.Heatmap(
        z=z,
        x=variants,
        y=RULES_ONLY,
        text=text,
        texttemplate="%{text}",
        colorscale="RdYlGn",
        zmid=0.0,
        hovertemplate="rule=%{y}<br>variant=%{x}<br>ΔCR=%{z:.3f}pp<extra></extra>",
        colorbar=dict(title="ΔCR (pp)"),
    ))
    fig.update_layout(
        title="Projected ΔCR_pp at convergence day — rule vs each variant's own V1 baseline (within-variant)",
        margin=dict(l=180, r=20, t=50, b=120),
        xaxis=dict(tickangle=-30),
        height=320,
    )
    return fig


def _termination_series(net_df: pd.DataFrame) -> pd.Series:
    """Per-strategy 'real termination day': from termination_day if present,
    falling back to days_run. Sources the headline 'days to converge' bar
    independently of how long the simulator was kept running for eval."""
    df = net_df.copy()
    if "termination_day" in df.columns:
        df["termination_day"] = df["termination_day"].fillna(df["days_run"])
        return df.groupby("strategy")["termination_day"].mean()
    return df.groupby("strategy")["days_run"].mean()


def _days_chart(net_df: pd.DataFrame) -> go.Figure:
    mean_days = _termination_series(net_df).reindex(STRATEGIES)
    fig = go.Figure(go.Bar(
        x=mean_days.index.tolist(),
        y=mean_days.values.tolist(),
        text=[f"{v:.1f}d" for v in mean_days.values],
        textposition="outside",
        marker_color=["#888"] + ["#1f77b4"] * (len(mean_days) - 1),
        hovertemplate="%{x}: %{y:.1f} days<extra></extra>",
    ))
    fig.add_hline(
        y=90.0, line_dash="dot", line_color="#aaa",
        annotation_text="max-days cap (90)", annotation_position="top right",
    )
    fig.update_layout(
        title="Mean days to terminate (across variants)",
        yaxis_title="days",
        margin=dict(l=50, r=20, t=50, b=80),
        height=300,
        xaxis=dict(tickangle=-20),
    )
    return fig


def _performance_section(net_df: pd.DataFrame) -> Tuple[str, List[Tuple[str, str]]]:
    rules_only = net_df[net_df["strategy"] != "baseline"]
    if len(rules_only):
        mean_dcr = rules_only.groupby("strategy")["ΔCR_pp"].mean()
        best_strat = str(mean_dcr.idxmax())
        best_value = float(mean_dcr.max())
        klass = "pos" if best_value > 0 else "neg"
        best_str = f"{best_value:+.3f}pp"
    else:
        best_strat = "—"
        best_str = "—"
        klass = ""

    days_avg = _termination_series(net_df)
    baseline_days = float(days_avg.get("baseline", float("nan")))
    rule_days_min = float(days_avg.reindex(RULES_ONLY).min())
    saved = baseline_days - rule_days_min if pd.notna(baseline_days) and pd.notna(rule_days_min) else float("nan")

    headline_items = [
        ("best rule (mean ΔCR)", best_strat, ""),
        ("best mean ΔCR_pp", best_str, klass),
        ("mean days V1 baseline", f"{baseline_days:.0f}" if pd.notna(baseline_days) else "—", ""),
        ("days saved (best rule)", f"{saved:+.0f}" if pd.notna(saved) else "—",
         "pos" if pd.notna(saved) and saved > 0 else ""),
    ]
    headline = headline_block(headline_items)

    sections: List[Tuple[str, str]] = [
        ("",
         "<p>If we shipped each rule's recommended winner-per-cell at its convergence day, "
         "what would expected CR be vs V1's baseline winners shipped at V1's convergence day? "
         "Heatmap rows = rules, columns = variants, color = ΔCR (pp) — head-to-head of the two "
         "steady-state CR numbers, no experimental-cost weighting. Bar chart = how many days "
         "each strategy took before terminating. "
         "<em>Note: ΔCR_pp can be positive even when a rule picks wrong winners — because baseline's "
         "undecided cells default to control.</em></p>"),
        ("ΔCR_pp vs V1 baseline (converged-day, steady-state)",
         figure_to_html_chunk(_performance_heatmap(net_df))),
        ("Time to terminate",
         figure_to_html_chunk(_days_chart(net_df))),
    ]
    return headline, sections


# ---------- assembly ----------

_EXTRA_CSS = """
.caption { font-size: 12.5px; color: #555; margin: 4px 0 8px; }
.section { background: #fff; padding: 20px 26px; margin: 20px 0; border-radius: 6px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); }
.section-h1 { font-size: 19px; margin: 0 0 6px; color: #1f77b4; }
.section-sub { font-size: 13px; color: #666; margin: 0 0 10px; }
hr { border: none; border-top: 1px solid #eee; margin: 8px 0 4px; }
p { line-height: 1.5; }
strong { color: #222; }
table.action-tbl { border-collapse: collapse; font-size: 12px; margin: 8px 0; width: auto; }
table.action-tbl th, table.action-tbl td { border: 1px solid #ddd; padding: 4px 8px; text-align: center; font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; }
table.action-tbl th { background: #f4f6f8; font-weight: 600; }
table.action-tbl td.truth { background: #eef3fa; font-weight: 600; }
table.action-tbl td.ref { background: #eef3fa; font-weight: 600; }
table.action-tbl td.match { background: #d8f0d8; }
table.action-tbl td.mismatch { background: #f7d4d4; }
table.action-tbl td.inprog { background: #ececec; color: #777; }
table.action-tbl td.projected { font-style: italic; opacity: 0.78; }
table.action-tbl td.projected .dag { color: #b85c00; font-weight: 600; margin-left: 2px; }
table.action-tbl .tag { color: #666; font-size: 10.5px; margin-left: 3px; }
h4.variant-h { font-size: 13.5px; margin: 18px 0 4px; color: #333; font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; }
table.sim-tbl { border-collapse: collapse; font-size: 11.5px; margin: 4px 0 10px; }
table.sim-tbl th, table.sim-tbl td { border: 1px solid #ddd; padding: 3px 8px; text-align: center; }
table.sim-tbl th { background: #f4f6f8; font-weight: 600; }
table.sim-tbl td.rule-name { font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; text-align: left; background: #fafafa; }
table.sim-tbl td.match { background: #d8f0d8; }
table.sim-tbl td.mismatch { background: #f7d4d4; }
table.sim-tbl td.inprog { background: #ececec; color: #777; }
.legend { display: inline-block; padding: 0 6px; border-radius: 2px; font-size: 11px; margin: 0 2px; }
.legend.match { background: #d8f0d8; }
.legend.mismatch { background: #f7d4d4; }
.legend.inprog { background: #ececec; color: #555; }
.sz-toggle { display: inline-flex; align-items: center; gap: 4px; margin: 4px 0 14px; padding: 4px 6px; background: #f7f9fb; border: 1px solid #e0e6ec; border-radius: 4px; }
.sz-toggle .sz-label { font-size: 12px; color: #777; padding: 0 6px 0 2px; }
.sz-btn { font-size: 12.5px; font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; padding: 4px 12px; border: 1px solid #ccd2d8; background: #fff; color: #333; cursor: pointer; border-radius: 3px; }
.sz-btn:hover:not(:disabled):not(.active) { background: #eef2f6; }
.sz-btn.active { background: #1f77b4; color: #fff; border-color: #1f77b4; }
.sz-btn:disabled { color: #bbb; background: #f4f4f4; cursor: not-allowed; }
table.size-lb td { font-size: 13px; padding: 8px 14px; }
table.size-lb td.rule-name { text-transform: lowercase; }
table.size-lb .lb-target { font-size: 10.5px; color: #888; font-weight: 400; }
tr.v1-baseline-row td { background: #fff8e1 !important; border-top: 2px solid #b8860b; border-bottom: 2px solid #b8860b; }
tr.v1-baseline-row td.rule-name { background: #fef3c7 !important; }
"""


def _wrap_section(title: str, subtitle: str, headline_html: str, blocks: List[Tuple[str, str]]) -> str:
    parts = [f'<div class="section">',
             f'<h2 class="section-h1">{title}</h2>',
             f'<p class="section-sub">{subtitle}</p>',
             headline_html]
    for heading, body in blocks:
        if heading:
            parts.append(f'<h3>{heading}</h3>')
        parts.append(body)
    parts.append('</div>')
    return "\n".join(parts)


def render_dashboard(merchant: str) -> Tuple[Path, Path]:
    cfg = load_merchant_config(merchant, REPO)
    m_lower = cfg.merchant_dir.name.lower()

    # Locate all four data sources.
    arch_path = archetype_path(REPO, m_lower, "base")
    if not arch_path.exists():
        raise SystemExit(f"missing archetype: {arch_path}. Run `python -m archetype_lab.cli.fit --merchant {merchant}`.")
    archetype = Archetype.from_json(arch_path)

    baseline_run = _latest_run_dir(REPO / "runs" / m_lower / "base" / "baseline")
    # Sections 1/2 + footer use the legacy `runs/<m>/variants/_summary/` path (== native data).
    summary_root = REPO / "runs" / m_lower / "variants" / "_summary"
    sim_csv = _latest_summary_csv(summary_root, "convergence_similarity.csv")
    net_csv = _latest_summary_csv(summary_root, "net_outcome.csv")
    # New: per-size dataframes for the size-toggled views in sections 3a/3b.
    size_dfs = _load_size_dfs(m_lower)
    available_sizes = [s for s in SIZE_ORDER if s in size_dfs]
    default_size = DEFAULT_SIZE if DEFAULT_SIZE in size_dfs else (available_sizes[0] if available_sizes else DEFAULT_SIZE)

    blocks: List[str] = []

    # Section 1
    arch_headline, arch_blocks = _archetype_section(archetype, baseline_run)
    blocks.append(_wrap_section(
        "1. Archetype Fidelity",
        "Does our synthetic data look like real TMC?",
        arch_headline, arch_blocks,
    ))

    # Section 2
    if baseline_run is not None:
        sim_headline, sim_blocks = _simulation_section(baseline_run)
    else:
        sim_headline = headline_block([("baseline run", "missing", "neg")])
        sim_blocks = [("", "<p>No V1 baseline run found. Run <code>python scripts/run_baseline.py --merchant TMC</code>.</p>")]
    blocks.append(_wrap_section(
        "2. Simulation vs Production",
        "Does V1 on simulated TMC make the same decisions it made on real TMC?",
        sim_headline, sim_blocks,
    ))

    # New Section 3 (top): rule × size leaderboard — the deciding view for size-conditioned shipping.
    net_dfs_by_size = {s: size_dfs[s]["net"] for s in available_sizes if size_dfs[s].get("net") is not None}
    if net_dfs_by_size:
        lb_html = _rule_size_leaderboard(size_dfs)
        # Sub-block: per-rule rank by size for THIS merchant — mirrors the cross-merchant
        # dashboard's rule-rank matrix but computed from this merchant's variants alone.
        rank_html = _rule_rank_matrix_html(size_dfs, cfg.v1.optimizing_metric)
        blocks.append(_wrap_section(
            "3. Rule × Size Leaderboard",
            "Mean projected ΔCR_pp and mean days-to-terminate per rule across merchant sizes — the headline view for size-conditioned rule choice.",
            "",
            [
                ("", lb_html),
                ("Rule rank by size (this merchant)", rank_html),
            ],
        ))

    # Section 3a — per-size convergence similarity panes, size-toggle button group at top.
    sim_panes_html: List[str] = []
    sizes_for_3a = [s for s in available_sizes if size_dfs[s].get("sim") is not None]
    for s in sizes_for_3a:
        sub_h, sub_blocks = _similarity_section(size_dfs[s]["sim"])
        pane_body = sub_h + "".join(body for _h, body in sub_blocks)
        hidden = "" if s == default_size else 'style="display:none"'
        sim_panes_html.append(
            f'<div class="size-pane-3a" data-size="{s}" {hidden}>{pane_body}</div>'
        )
    if sim_panes_html:
        toggle = _size_toggle_html("3a", sizes_for_3a, default_size if default_size in sizes_for_3a else sizes_for_3a[0])
        sim_inner = toggle + "".join(sim_panes_html)
    else:
        sim_inner = "<p>Run <code>python scripts/convergence_similarity.py --merchant TMC --size &lt;size&gt;</code>.</p>"
    blocks.append(_wrap_section(
        "3a. Convergence Similarity by Cell",
        "Per signal combination, do the strategies converge to the same winner? Toggle merchant size to compare.",
        "",
        [("", sim_inner)],
    ))

    # Section 3b — per-size performance panes, size-toggle at top. Same pattern.
    net_panes_html: List[str] = []
    sizes_for_3b = [s for s in available_sizes if size_dfs[s].get("net") is not None]
    for s in sizes_for_3b:
        sub_h, sub_blocks = _performance_section(size_dfs[s]["net"])
        pane_body = sub_h + "".join(body for _h, body in sub_blocks)
        hidden = "" if s == default_size else 'style="display:none"'
        net_panes_html.append(
            f'<div class="size-pane-3b" data-size="{s}" {hidden}>{pane_body}</div>'
        )
    if net_panes_html:
        toggle = _size_toggle_html("3b", sizes_for_3b, default_size if default_size in sizes_for_3b else sizes_for_3b[0])
        net_inner = toggle + "".join(net_panes_html)
    else:
        net_inner = "<p>Run <code>python scripts/net_outcome.py --merchant TMC --size &lt;size&gt;</code>.</p>"
    blocks.append(_wrap_section(
        "3b. Performance vs V1",
        "How much CR lift does each rule produce vs V1's baseline? Toggle merchant size to compare.",
        "",
        [("", net_inner)],
    ))

    # Footer with data provenance.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    source_lines = [
        f"archetype: <code>{arch_path.relative_to(REPO)}</code>",
        f"baseline run: <code>{baseline_run.relative_to(REPO) if baseline_run else '—'}</code>",
        f"convergence_similarity: <code>{sim_csv.relative_to(REPO) if sim_csv else '—'}</code>",
        f"net_outcome: <code>{net_csv.relative_to(REPO) if net_csv else '—'}</code>",
    ]
    footer_html = (
        f'<p class="meta">Generated {now}. Sources:<br>'
        + "<br>".join(source_lines) +
        f'</p><style>{_EXTRA_CSS}</style>'
        + _SIZE_TOGGLE_JS
    )

    page_title = f"{cfg.merchant_name} — convergence dashboard"
    page_html = wrap_html(
        sections=[("", b) for b in blocks],
        page_title=page_title,
        headline_html="",
        footer_html=footer_html,
    )

    # Write to stable path + timestamped archive.
    stable_path = REPO / "runs" / m_lower / "dashboard.html"
    stable_path.parent.mkdir(parents=True, exist_ok=True)
    stable_path.write_text(page_html, encoding="utf-8")

    archive_root = REPO / "runs" / m_lower / "dashboards"
    archive_root.mkdir(parents=True, exist_ok=True)
    archive_dir = archive_root / next_run_name(archive_root)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / "dashboard.html"
    shutil.copy(stable_path, archive_path)
    return stable_path, archive_path
