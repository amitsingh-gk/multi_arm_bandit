"""Per-rule × all-variants HTML card.

For one merchant + one rule, walks every variant under
`runs/<merchant_lower>/variants/<variant>/` (and `<variant>/<rule>/`), aggregates
day_on_day CR / Prepaid for variant-baseline vs rule, computes per-cell decision
parity (rule winner vs V1 baseline winner), and renders a single HTML card.

Public: `render_variant_comparison_card(merchant, rule, out_dir=None) -> Path`.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.compare_rule_to_baseline import build_decision_parity  # noqa: E402
from scripts.rule_performance import _aggregate  # noqa: E402
from shared.merchant_config import load_merchant_config  # noqa: E402
from viz._chart_utils import (  # noqa: E402
    bar_with_baseline,
    figure_to_html_chunk,
    headline_block,
    heatmap_27cells,
    scatter_tradeoff,
    wrap_html,
)

from shared.paths import RUN_NAME_PATTERN as TS_PAT  # noqa: E402
RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]


def _latest_ts(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cs = sorted(p for p in parent.iterdir() if p.is_dir() and TS_PAT.match(p.name))
    return cs[-1] if cs else None


def _variant_runs_root(merchant_lower: str) -> Path:
    """Canonical: runs/<m_lower>/variants/ (the path cfg.variant_runs_dir resolves to)."""
    return REPO / "runs" / merchant_lower / "variants"


def _merchant_baseline_fallback(merchant_lower: str) -> Optional[Path]:
    return _latest_ts(REPO / "runs" / merchant_lower / "base" / "baseline")


def _truth_from_meta(rule_dir: Path) -> Dict[Tuple[str, str, str], Tuple[str, str]]:
    """`variant_winner_per_cell` from the rule run's meta.json (pipe-separated keys)."""
    raw = json.loads((rule_dir / "meta.json").read_text()).get("variant_winner_per_cell", {})
    out: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in raw.items():
        s1, s2, s3 = [p.strip() for p in (key.split("|") if "|" in key else key.split(","))]
        if isinstance(arms, str):
            a1, a2 = arms.split("|") if "|" in arms else arms.split(",")
        else:
            a1, a2 = arms
        out[(s1, s2, s3)] = (str(a1), str(a2))
    return out


@dataclass
class VariantRow:
    variant: str
    baseline_cr_pct: float
    rule_cr_pct: float
    delta_cr_pp: float
    baseline_prepaid_pct: float
    rule_prepaid_pct: float
    delta_prepaid_pp: float
    baseline_days_run: Optional[int]
    rule_days_run: Optional[int]
    rule_status: Optional[str]
    parity_match_rate: Optional[float]
    parity_by_cell: Dict[Tuple[str, str, str], Optional[float]]  # 1.0/0.0/None


def build_variant_row(merchant_lower: str, variant: str, rule: str) -> Optional[VariantRow]:
    """Aggregate + parity numbers for one variant; None if data missing."""
    vroot = _variant_runs_root(merchant_lower) / variant
    rule_dir = _latest_ts(vroot / rule)
    if rule_dir is None:
        print(f"  SKIP {variant}: no rule run at {vroot / rule}", file=sys.stderr)
        return None

    baseline_dir = _latest_ts(vroot) or _merchant_baseline_fallback(merchant_lower)
    if baseline_dir is None:
        print(f"  SKIP {variant}: no variant baseline and no merchant fallback", file=sys.stderr)
        return None

    try:
        base_agg = _aggregate(baseline_dir / "day_on_day.csv")
        rule_agg = _aggregate(rule_dir / "day_on_day.csv")
    except Exception as e:
        print(f"  SKIP {variant}: aggregate failed ({e})", file=sys.stderr)
        return None

    base_meta = json.loads((baseline_dir / "meta.json").read_text())
    rule_meta = json.loads((rule_dir / "meta.json").read_text())

    parity_match_rate: Optional[float] = None
    parity_by_cell: Dict[Tuple[str, str, str], Optional[float]] = {}
    try:
        truth = _truth_from_meta(rule_dir)
        parity = build_decision_parity(baseline_dir, rule_dir, truth)
        both = (parity["rule_state"] != "in_progress") & (parity["baseline_state"] != "in_progress")
        n_both = int(both.sum())
        if n_both > 0:
            parity_match_rate = float(((parity["rule_vs_baseline"] == "match") & both).sum()) / n_both
        for _, r in parity.iterrows():
            key = (r["S1"], r["S2"], r["S3"])
            parity_by_cell[key] = (
                1.0 if r["rule_vs_baseline"] == "match"
                else 0.0 if r["rule_vs_baseline"] == "differ"
                else None
            )
    except Exception as e:
        print(f"  parity failed for {variant}: {e}", file=sys.stderr)

    return VariantRow(
        variant=variant,
        baseline_cr_pct=base_agg["CR%"],
        rule_cr_pct=rule_agg["CR%"],
        delta_cr_pp=round(rule_agg["CR%"] - base_agg["CR%"], 4),
        baseline_prepaid_pct=base_agg["Prepaid%"],
        rule_prepaid_pct=rule_agg["Prepaid%"],
        delta_prepaid_pp=round(rule_agg["Prepaid%"] - base_agg["Prepaid%"], 4),
        baseline_days_run=base_meta.get("days_run"),
        rule_days_run=rule_meta.get("days_run"),
        rule_status=rule_meta.get("status"),
        parity_match_rate=parity_match_rate,
        parity_by_cell=parity_by_cell,
    )


def _discover_variants(merchant_lower: str, rule: str) -> List[str]:
    root = _variant_runs_root(merchant_lower)
    if not root.exists():
        return []
    return [c.name for c in sorted(root.iterdir())
            if c.is_dir() and not c.name.startswith("_") and (c / rule).exists()]


def _sign_class(v: float) -> str:
    return "pos" if v > 0 else ("neg" if v < 0 else "")


def render_variant_comparison_card(
    merchant: str, rule: str, out_dir: Optional[Path] = None,
) -> Path:
    """Render per-rule × all-variants HTML card for one merchant.

    Defaults `out_dir` to runs/<m_lower>/variants/_summary/<ts>/ (new ts per call).
    """
    cfg = load_merchant_config(merchant, REPO)
    m_lower = cfg.merchant_dir.name.lower()

    rows = [r for r in (build_variant_row(m_lower, v, rule)
                        for v in _discover_variants(m_lower, rule)) if r is not None]

    if out_dir is None:
        from shared.paths import next_run_name
        summary_root = _variant_runs_root(m_lower) / "_summary"
        summary_root.mkdir(parents=True, exist_ok=True)
        out_dir = summary_root / next_run_name(summary_root)
    out_dir.mkdir(parents=True, exist_ok=True)

    n = len(rows)
    n_done = sum(1 for r in rows if r.rule_status == "completed")
    mean_dcr = (sum(r.delta_cr_pp for r in rows) / n) if n else 0.0
    mean_dprepaid = (sum(r.delta_prepaid_pp for r in rows) / n) if n else 0.0
    days_vals = [r.rule_days_run for r in rows if r.rule_days_run is not None]
    mean_days = (sum(days_vals) / len(days_vals)) if days_vals else 0.0
    headline_html = headline_block([
        ("rule", rule, ""),
        ("merchant", cfg.merchant_name, ""),
        ("variants compared", str(n), ""),
        ("rule status=completed", f"{n_done}/{n}", ""),
        ("mean ΔCR (pp)", f"{mean_dcr:+.3f}", _sign_class(mean_dcr)),
        ("mean ΔPrepaid (pp)", f"{mean_dprepaid:+.3f}", _sign_class(mean_dprepaid)),
        ("mean rule days_run", f"{mean_days:.1f}", ""),
    ])

    title = f"{cfg.merchant_name} — rule={rule} — variant comparison"
    sections: List[Tuple[str, str]] = []

    if n == 0:
        sections.append(("No data",
                         f"<p><em>No variant runs found under runs/variants/{m_lower}/ "
                         f"for rule '{rule}'.</em></p>"))
        out_path = out_dir / f"variant_comparison_card_{rule}.html"
        out_path.write_text(wrap_html(sections, page_title=title, headline_html=headline_html))
        return out_path

    labels = [r.variant for r in rows]
    days_x = [r.rule_days_run if r.rule_days_run is not None else 0 for r in rows]

    # 1. Tradeoff scatter
    sections.append(("Tradeoff: speed vs CR retention", figure_to_html_chunk(scatter_tradeoff(
        x=days_x, y=[r.delta_cr_pp for r in rows], labels=labels,
        x_label="days_run (rule)", y_label="ΔCR (pp) — rule vs variant baseline",
        title=f"Rule = {rule} — speed vs CR retention across {cfg.merchant_name} variants",
        color=[r.delta_prepaid_pp for r in rows], color_label="ΔPrepaid (pp)",
    ))))

    # 2. Per-variant aggregate bars (three side-by-side)
    base_days = [r.baseline_days_run for r in rows if r.baseline_days_run is not None]
    avg_base_days = (sum(base_days) / len(base_days)) if base_days else 0.0
    bars = [
        bar_with_baseline([r.delta_cr_pp for r in rows], labels, baseline_value=0.0,
                          title="ΔCR (pp) per variant", y_label="ΔCR (pp)"),
        bar_with_baseline([r.delta_prepaid_pp for r in rows], labels, baseline_value=0.0,
                          title="ΔPrepaid (pp) per variant", y_label="ΔPrepaid (pp)"),
        bar_with_baseline(days_x, labels, baseline_value=avg_base_days,
                          title="days_run per variant (rule)", y_label="days"),
    ]
    bars_html = ("<div style=\"display:flex; gap:8px; flex-wrap:wrap;\">"
                 + "".join(f"<div style=\"flex:1; min-width:380px;\">{figure_to_html_chunk(b)}</div>"
                          for b in bars)
                 + "</div>")
    sections.append(("Per-variant aggregates", bars_html))

    # 3. Overlap with V1 per variant — % of cells where rule and V1 picked the same winner.
    sections.append(("Overlap with V1 per variant", figure_to_html_chunk(bar_with_baseline(
        [r.parity_match_rate if r.parity_match_rate is not None else 0.0 for r in rows],
        labels, baseline_value=None,
        title="Overlap with V1 — % cells where rule winner = V1 baseline winner",
        y_label="overlap with V1 (among cells decided by both)",
    ))))

    # 4. Mini 27-cell parity heatmaps per variant
    heatmaps = []
    for r in rows:
        text = {k: ("match" if v == 1.0 else "differ" if v == 0.0 else "—")
                for k, v in r.parity_by_cell.items()}
        heatmaps.append(figure_to_html_chunk(heatmap_27cells(
            r.parity_by_cell, title=f"{r.variant} — parity (1=match, 0=differ)",
            cmid=0.5, text_by_cell=text, z_label="parity",
        )))
    sections.append(("Per-variant 27-cell parity", "\n".join(heatmaps)))

    page = wrap_html(
        sections, page_title=title, headline_html=headline_html,
        footer_html=(f"<p class=\"meta\">generated {datetime.now(timezone.utc).isoformat()} — "
                     f"rows rendered: {n}</p>"),
    )
    out_path = out_dir / f"variant_comparison_card_{rule}.html"
    out_path.write_text(page)
    return out_path
