"""Projected steady-state CR / Prepaid for each (variant × strategy).

Asks: "if I deployed this strategy's winner-per-cell tomorrow, what's the
expected next-day CR and Prepaid?" Answered by projecting through the variant
archetype's `joint_cell_pmf` and `signal_action_truth`:

  proj_CR      = Σ over decided cells [ pmf[c] × cr_truth[c, winner_by_strategy[c]] ]
               + Σ over undecided cells [ pmf[c] × cr_truth[c, ('control','control')] ]
  proj_Prepaid = same, with prepaid_rate.

For "undecided cells" the strategy hasn't shipped a recommendation. We project
those as control because that's the safe default an operator would deploy.

Outputs to runs/<m_lower>/variants/_summary/<ts>/:
  - net_outcome.csv  (one row per variant × strategy)
  - net_outcome.md   (per-variant tables: days, decided, proj_CR%, ΔCR, ΔPrepaid)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from simulator.archetype import Archetype
from shared.paths import RUN_NAME_PATTERN, next_run_name
from shared.sizes import SIZES, DEFAULT_SIZE

from scripts.compare_rule_to_baseline import (
    _ground_truth_winners,
    _terminal_state_from_final_grid,
)

STRATEGIES = ["baseline", "hard_stop", "hard_stop_15d", "hard_stop_7d", "hard_stop_3d", "traffic_convergence", "long_tail_projection"]
CONTROL_ACTION: Tuple[str, str] = ("control", "control")


def _latest_run(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cands = [p for p in parent.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name)]
    return sorted(cands)[-1] if cands else None


def _meta(run_dir: Path) -> Dict[str, Any]:
    return json.loads((run_dir / "meta.json").read_text())


def _cr_prepaid_for(archetype: Archetype, cell: Tuple[str, str, str], action: Tuple[Any, Any]) -> Tuple[float, float]:
    """Look up (cr, prepaid_rate) in the archetype's signal_action_truth, falling back to merchant-wide."""
    key = (cell, action)
    if key in archetype.signal_action_truth:
        t = archetype.signal_action_truth[key]
        return float(t.cr), float(t.prepaid_rate)
    mw = archetype.merchant_wide_action_truth.get(action)
    if mw is None:
        return 0.0, 0.0
    return float(mw.cr), float(mw.prepaid_rate)


def _normalize_action(winner: Optional[Tuple[Any, Any]]) -> Tuple[Any, Any]:
    """Coerce final_grid action types to match archetype keys: control stays string, treatment becomes int tuple."""
    if winner is None:
        return CONTROL_ACTION
    a1, a2 = winner
    if str(a1) == "control" and str(a2) == "control":
        return CONTROL_ACTION
    try:
        return (int(a1), int(a2))
    except (TypeError, ValueError):
        return (a1, a2)


def project_strategy(
    archetype: Archetype,
    terminal: Dict[Tuple[str, str, str], Dict[str, Any]],
) -> Dict[str, float]:
    """Project CR/Prepaid for one strategy's terminal winners across all archetype cells."""
    proj_cr = 0.0
    proj_prep = 0.0
    decided = 0
    total = 0
    for cell, pmf in archetype.joint_cell_pmf.items():
        total += 1
        term = terminal.get(cell)
        if term is None or term["state"] == "in_progress" or term["winner"] is None:
            action = CONTROL_ACTION
        else:
            action = _normalize_action(term["winner"])
            decided += 1
        cr, prep = _cr_prepaid_for(archetype, cell, action)
        proj_cr += pmf * cr
        proj_prep += pmf * prep
    return {
        "proj_CR": proj_cr,
        "proj_Prepaid": proj_prep,
        "cells_decided": decided,
        "n_cells_total": total,
    }


def compute_regret_pp(
    archetype: Archetype,
    terminal: Dict[Tuple[str, str, str], Dict[str, Any]],
) -> float:
    """PMF-weighted regret (in pp) vs the archetype's ground-truth winner-per-cell.

    For each cell with positive pmf:
        regret += pmf * max(0, cr_ground_truth - cr_strategy_pick)

    Higher = worse decision quality vs the ground truth that was baked into the
    variant. Strategy picks come from `terminal[cell]["winner"]`; undecided
    cells (state == "in_progress" / winner is None) project to control.
    """
    archetype_path = Path(archetype.provenance.get("archetype_path", ""))
    # We re-parse ground truth from provenance directly so we don't need a path.
    raw = archetype.provenance.get("variant_winner_per_cell")
    if not raw:
        return 0.0
    ground_truth: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in raw.items():
        parts = key.split("|") if "|" in key else key.split(",")
        s1, s2, s3 = [p.strip() for p in parts]
        if isinstance(arms, str):
            a1, a2 = arms.split("|") if "|" in arms else arms.split(",")
        else:
            a1, a2 = arms
        ground_truth[(s1, s2, s3)] = (str(a1), str(a2))

    regret = 0.0
    for cell, pmf in archetype.joint_cell_pmf.items():
        if pmf <= 0:
            continue
        gt = ground_truth.get(cell)
        if gt is None:
            continue
        gt_action = _normalize_action(gt)
        term = terminal.get(cell)
        if term is None or term["state"] == "in_progress" or term["winner"] is None:
            pick_action = CONTROL_ACTION
        else:
            pick_action = _normalize_action(term["winner"])
        cr_gt, _ = _cr_prepaid_for(archetype, cell, gt_action)
        cr_pick, _ = _cr_prepaid_for(archetype, cell, pick_action)
        regret += pmf * max(0.0, cr_gt - cr_pick)
    return regret * 100.0


def _termination_day_from_daily_summary(run_dir: Path) -> Optional[int]:
    """First day on which V1 reported status='completed' (the rule's real termination
    day, independent of how long the simulator was kept running for eval purposes).
    Returns None if status never flipped (baseline in_progress runs)."""
    path = run_dir / "daily_summary.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path)
    if df.empty or "status" not in df.columns or "day" not in df.columns:
        return None
    completed = df[df["status"] == "completed"]
    if completed.empty:
        return None
    return int(completed["day"].min())


def _realized_from_day_on_day(run_dir: Path) -> Dict[str, Any]:
    """Sum orders/requests/prepaid_orders across all rows of day_on_day.csv.

    Returns realized CR%, realized Prepaid%, and days_simulated (distinct dates).
    """
    path = run_dir / "day_on_day.csv"
    if not path.exists():
        return {"realized_CR": None, "realized_Prepaid": None, "days_simulated": None}
    df = pd.read_csv(path)
    if df.empty or "requests" not in df.columns:
        return {"realized_CR": None, "realized_Prepaid": None, "days_simulated": 0}
    total_req = float(df["requests"].sum())
    total_ord = float(df["orders"].sum()) if "orders" in df.columns else 0.0
    total_prep = float(df["prepaid_orders"].sum()) if "prepaid_orders" in df.columns else 0.0
    cr = (total_ord / total_req * 100.0) if total_req > 0 else 0.0
    prep = (total_prep / total_ord * 100.0) if total_ord > 0 else 0.0
    days_simulated = int(df["date"].nunique()) if "date" in df.columns else None
    return {
        "realized_CR": round(cr, 4),
        "realized_Prepaid": round(prep, 4),
        "days_simulated": days_simulated,
    }


# realized_* columns reflect actual orders/requests from day_on_day.csv across
# the full simulated horizon, including the rule's pre-termination exploration
# cost. Use these as the honest comparison; proj_* is the steady-state
# projection of the picks alone.
def build_rows(cfg, variants: List[str], size: str = DEFAULT_SIZE) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    v1 = cfg.v1
    proj_kwargs = dict(
        project_undecided=True,
        optimizing_metric=v1.optimizing_metric,
        sufficing_metric=v1.sufficing_metric,
        optimizing_threshold=v1.optimizing_threshold,
        sufficing_threshold=v1.sufficing_threshold,
    )
    variants_root = cfg.variant_runs_dir_for(size)
    for v in variants:
        variant_root = variants_root / v
        archetype_path = cfg.variants_dir / f"{v}.json"
        if not archetype_path.exists():
            continue
        archetype = Archetype.from_json(archetype_path)

        # Baseline projection acts as the within-variant reference.
        baseline_dir = _latest_run(variant_root)
        if baseline_dir is None:
            continue
        baseline_terminal = _terminal_state_from_final_grid(baseline_dir, **proj_kwargs)
        baseline_meta = _meta(baseline_dir)
        baseline_proj = project_strategy(archetype, baseline_terminal)
        baseline_cr = baseline_proj["proj_CR"]
        baseline_prep = baseline_proj["proj_Prepaid"]
        baseline_regret = compute_regret_pp(archetype, baseline_terminal)
        baseline_real = _realized_from_day_on_day(baseline_dir)
        baseline_realized_cr = baseline_real["realized_CR"]

        rows.append({
            "variant": v,
            "strategy": "baseline",
            "days_run": baseline_meta.get("days_run"),
            "termination_day": _termination_day_from_daily_summary(baseline_dir),
            "days_simulated": baseline_real["days_simulated"],
            "status": baseline_meta.get("status"),
            "cells_decided": f"{baseline_proj['cells_decided']}/{baseline_proj['n_cells_total']}",
            "proj_CR%": round(baseline_cr * 100, 4),
            "proj_Prepaid%": round(baseline_prep * 100, 4),
            "ΔCR_pp": 0.0,
            "ΔPrepaid_pp": 0.0,
            "realized_CR%": baseline_real["realized_CR"],
            "realized_Prepaid%": baseline_real["realized_Prepaid"],
            "realized_ΔCR_pp": 0.0,
            "regret_pp": round(baseline_regret, 4),
        })

        for strat in STRATEGIES[1:]:
            rule_dir = _latest_run(variant_root / strat)
            if rule_dir is None:
                continue
            rule_terminal = _terminal_state_from_final_grid(rule_dir, **proj_kwargs)
            rule_meta = _meta(rule_dir)
            proj = project_strategy(archetype, rule_terminal)
            regret = compute_regret_pp(archetype, rule_terminal)
            rule_real = _realized_from_day_on_day(rule_dir)
            realized_dcr = (
                round(rule_real["realized_CR"] - baseline_realized_cr, 4)
                if rule_real["realized_CR"] is not None and baseline_realized_cr is not None
                else None
            )
            rows.append({
                "variant": v,
                "strategy": strat,
                "days_run": rule_meta.get("days_run"),
                "termination_day": _termination_day_from_daily_summary(rule_dir),
                "days_simulated": rule_real["days_simulated"],
                "status": rule_meta.get("status"),
                "cells_decided": f"{proj['cells_decided']}/{proj['n_cells_total']}",
                "proj_CR%": round(proj["proj_CR"] * 100, 4),
                "proj_Prepaid%": round(proj["proj_Prepaid"] * 100, 4),
                "ΔCR_pp": round((proj["proj_CR"] - baseline_cr) * 100, 4),
                "ΔPrepaid_pp": round((proj["proj_Prepaid"] - baseline_prep) * 100, 4),
                "realized_CR%": rule_real["realized_CR"],
                "realized_Prepaid%": rule_real["realized_Prepaid"],
                "realized_ΔCR_pp": realized_dcr,
                "regret_pp": round(regret, 4),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        col_order = [
            "variant", "strategy", "days_run", "termination_day", "days_simulated", "status",
            "cells_decided", "proj_CR%", "proj_Prepaid%", "ΔCR_pp", "ΔPrepaid_pp",
            "realized_CR%", "realized_Prepaid%", "realized_ΔCR_pp", "regret_pp",
        ]
        df = df[[c for c in col_order if c in df.columns]]
    return df


def _wide(df: pd.DataFrame, value_col: str) -> pd.DataFrame:
    return (df
            .pivot(index="variant", columns="strategy", values=value_col)
            .reindex(columns=STRATEGIES))


def _md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(r[c]) if pd.notna(r[c]) else "—" for c in cols) + " |")
    return "\n".join(lines)


def write_markdown(df: pd.DataFrame, merchant: str, out_path: Path) -> None:
    days_w = _wide(df, "days_run").reset_index()
    cr_w = _wide(df, "proj_CR%").reset_index()
    prep_w = _wide(df, "proj_Prepaid%").reset_index()
    dcr_w = _wide(df, "ΔCR_pp").reset_index()
    dprep_w = _wide(df, "ΔPrepaid_pp").reset_index()
    regret_w = _wide(df, "regret_pp").reset_index()
    decided_w = _wide(df, "cells_decided").reset_index()
    realized_cr_w = _wide(df, "realized_CR%").reset_index() if "realized_CR%" in df.columns else None
    realized_dcr_w = _wide(df, "realized_ΔCR_pp").reset_index() if "realized_ΔCR_pp" in df.columns else None

    lines: List[str] = []
    lines.append(f"# Net outcome (steady-state projection) — {merchant}")
    lines.append("")
    lines.append("Projection: for each (variant × strategy), apply the strategy's terminal winner-per-cell")
    lines.append("against the variant archetype's `joint_cell_pmf` and `signal_action_truth`. Undecided cells")
    lines.append("are projected to a V1-threshold winner (no min-orders gate); if the projection still ships")
    lines.append("control, the cell projects as control.")
    lines.append("")
    lines.append("`proj_CR%` and `proj_Prepaid%` are next-day expected values if you shipped the recommendation.")
    lines.append("`ΔCR_pp` / `ΔPrepaid_pp` are vs the same variant's no-rule baseline projection (within-variant).")
    lines.append("`regret_pp` is the pmf-weighted CR gap (pp) between the strategy's pick and the variant's")
    lines.append("ground-truth winner-per-cell — lower is better.")
    lines.append("")
    lines.append("## Days run (lower is faster)")
    lines.append("")
    lines.append(_md(days_w))
    lines.append("")
    lines.append("## Cells decided (terminal at run end)")
    lines.append("")
    lines.append(_md(decided_w))
    lines.append("")
    lines.append("## Projected CR%")
    lines.append("")
    lines.append(_md(cr_w))
    lines.append("")
    lines.append("## Projected Prepaid%")
    lines.append("")
    lines.append(_md(prep_w))
    lines.append("")
    lines.append("## ΔCR (pp) vs variant's own no-rule baseline projection")
    lines.append("")
    lines.append(_md(dcr_w))
    lines.append("")
    lines.append("## ΔPrepaid (pp) vs variant's own no-rule baseline projection")
    lines.append("")
    lines.append(_md(dprep_w))
    lines.append("")
    if realized_cr_w is not None:
        lines.append("## Realized CR% (orders/requests over full simulated horizon)")
        lines.append("")
        lines.append("Honest comparison: actual orders divided by actual requests across every day of "
                     "the run, including the rule's pre-termination exploration cost. Use this rather "
                     "than proj_CR% for apples-to-apples rule comparisons.")
        lines.append("")
        lines.append(_md(realized_cr_w))
        lines.append("")
    if realized_dcr_w is not None:
        lines.append("## Realized ΔCR_pp (rule − baseline, same variant)")
        lines.append("")
        lines.append(_md(realized_dcr_w))
        lines.append("")
    lines.append("## Regret (pp) vs ground-truth winners — lower is better")
    lines.append("")
    lines.append(_md(regret_w))
    lines.append("")
    lines.append("## Long form (one row per variant × strategy)")
    lines.append("")
    lines.append(_md(df))
    out_path.write_text("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    ap.add_argument("--size", default=DEFAULT_SIZE, choices=sorted(SIZES),
                    help=f"Merchant-size tier. Default '{DEFAULT_SIZE}' = legacy path "
                         f"runs/<m>/variants/. Other sizes read runs/<m>/sizes/<size>/variants/.")
    args = ap.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    spec = json.loads(cfg.variants_spec_path.read_text())
    variants = [e["name"] for e in spec["variants"]]

    df = build_rows(cfg, variants, size=args.size)

    summary_root = cfg.variant_runs_dir_for(args.size) / "_summary"
    summary_root.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(summary_root)
    out_dir = summary_root / ts
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "net_outcome.csv", index=False)
    write_markdown(df, args.merchant, out_dir / "net_outcome.md")

    print("\n## Projected CR% (within-variant ΔCR_pp vs baseline)\n")
    print(_wide(df, "proj_CR%").to_string())
    print("\n## ΔCR_pp\n")
    print(_wide(df, "ΔCR_pp").to_string())
    print("\n## ΔPrepaid_pp\n")
    print(_wide(df, "ΔPrepaid_pp").to_string())
    print(f"\nFiles:")
    print(f"  {(out_dir / 'net_outcome.csv').relative_to(REPO)}")
    print(f"  {(out_dir / 'net_outcome.md').relative_to(REPO)}")


if __name__ == "__main__":
    main()
