"""Day-91 CR / Prepaid for each (variant × strategy), evaluated on V1 baseline's grid.

Asks: "if I deployed this strategy's winner-per-cell tomorrow, what daily CR /
Prepaid would V1 baseline's own day-91 data say I would see?" V1 baseline is the
reference — every strategy's picks are looked up against the SAME V1 baseline
day-91 `final_grid.csv` cum-CR / cum-Prepaid columns, weighted by the variant
archetype's `joint_cell_pmf`.

  proj_CR      = Σ over cells [ pmf[c] × baseline_grid_cr[c, pick_by_strategy[c]] ]
  proj_Prepaid = same, with the sufficing metric.

V1 baseline's own pick = argmax over threshold-passing arms on its grid (or
control). By construction no other strategy's pick can score above V1 baseline
on this metric except via the sufficing-guardrail edge case (an arm V1 killed
for a prepaid drop that a rule kept). `gap_vs_baseline_pp` measures the
pmf-weighted positive gap from baseline's pick on baseline's grid — always ≥ 0.

Undecided cells (state == in_progress / winner == None) project to control.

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


def _normalize_action(winner: Optional[Tuple[Any, Any]]) -> Tuple[Any, Any]:
    """Coerce final_grid action types to canonical: control stays string, treatment becomes int tuple."""
    if winner is None:
        return CONTROL_ACTION
    a1, a2 = winner
    if str(a1) == "control" and str(a2) == "control":
        return CONTROL_ACTION
    try:
        return (int(a1), int(a2))
    except (TypeError, ValueError):
        return (a1, a2)


def _load_baseline_grid_lookup(
    baseline_dir: Path,
    *,
    optimizing_metric: str,
    sufficing_metric: str,
) -> Dict[Tuple[Tuple[str, str, str], Tuple[Any, Any]], Dict[str, float]]:
    """Read V1 baseline's day-91 final_grid and index cum-CR / cum-Prepaid by (cell, action).

    Always returns `{"cr": <conversion_rate cum>, "prepaid": <prepaid_rate cum>}` per
    (cell, action) — the keys are semantic (not role-based), so callers can pick which
    is optimising vs sufficing for the merchant. `coalesce_cum_rates` bridges V1's
    uppercase CR/Prepaid columns into the lowercase columns. Action keys are
    normalized to match `_normalize_action` outputs.
    """
    from simulator.rules.base import coalesce_cum_rates

    g = pd.read_csv(baseline_dir / "final_grid.csv", encoding="utf-8-sig")
    g = coalesce_cum_rates(g, optimizing_metric=optimizing_metric, sufficing_metric=sufficing_metric)
    out: Dict[Tuple[Tuple[str, str, str], Tuple[Any, Any]], Dict[str, float]] = {}
    for _, row in g.iterrows():
        cell = (str(row["S1"]), str(row["S2"]), str(row["S3"]))
        a1, a2 = str(row["A1"]), str(row["A2"])
        if a1 == "control" and a2 == "control":
            action: Tuple[Any, Any] = CONTROL_ACTION
        else:
            try:
                action = (int(a1), int(a2))
            except (TypeError, ValueError):
                action = (a1, a2)
        out[(cell, action)] = {
            "cr": float(row["conversion_rate"]),
            "prepaid": float(row["prepaid"]),
        }
    return out


def project_strategy(
    baseline_lookup: Dict[Tuple[Tuple[str, str, str], Tuple[Any, Any]], Dict[str, float]],
    joint_cell_pmf: Dict[Tuple[str, str, str], float],
    terminal: Dict[Tuple[str, str, str], Dict[str, Any]],
    *,
    optimizing_metric: str,
    sufficing_metric: str,
    optimizing_threshold: float,
    sufficing_threshold: float,
) -> Dict[str, float]:
    """Day-91 CR / Prepaid for one strategy's picks, evaluated on V1 baseline's day-91 grid
    AND filtered by V1's own threshold rule.

    For each cell, the strategy's pick is run through V1's verdict on baseline's grid:
      - if `(pick_CR − control_CR) ≥ optimizing_threshold` AND
        `(pick_Prepaid − control_Prepaid) ≥ −sufficing_threshold`, use the pick's CR/Prepaid
      - otherwise V1 would not have shipped that pick → fall back to control's CR/Prepaid

    Because V1 baseline's own pick is by construction the argmax over arms that pass both
    thresholds on baseline's grid (or control if no arm passes), V1 baseline's effective
    CR ≡ its actual pick's CR. Every other strategy's effective CR ≤ V1 baseline's →
    `ΔCR_pp ≤ 0` for rules by construction. There is no longer a sufficing- or
    optimising-edge case that lets a rule exceed V1 baseline.
    """
    proj_cr = 0.0
    proj_prep = 0.0
    decided = 0
    total = 0
    # Semantic keys: optimising_key / sufficing_key tell us which of "cr"/"prepaid"
    # is the optimising metric for this merchant.
    _SEMANTIC = {"conversion_rate": "cr", "prepaid": "prepaid"}
    opt_key = _SEMANTIC.get(optimizing_metric, "cr")
    suf_key = _SEMANTIC.get(sufficing_metric, "prepaid")
    for cell, pmf in joint_cell_pmf.items():
        total += 1
        cell_key = tuple(str(s) for s in cell)
        term = terminal.get(cell)
        if term is None or term["state"] == "in_progress" or term["winner"] is None:
            action = CONTROL_ACTION
        else:
            action = _normalize_action(term["winner"])
            decided += 1

        control_v = baseline_lookup.get((cell_key, CONTROL_ACTION), {"cr": 0.0, "prepaid": 0.0})
        if action == CONTROL_ACTION:
            effective_cr = control_v["cr"]
            effective_prep = control_v["prepaid"]
        else:
            action_v = baseline_lookup.get((cell_key, action))
            if action_v is None:
                effective_cr = control_v["cr"]
                effective_prep = control_v["prepaid"]
            else:
                passes_opt = (action_v[opt_key] - control_v[opt_key]) >= optimizing_threshold
                passes_suf = (action_v[suf_key] - control_v[suf_key]) >= -sufficing_threshold
                if passes_opt and passes_suf:
                    effective_cr = action_v["cr"]
                    effective_prep = action_v["prepaid"]
                else:
                    effective_cr = control_v["cr"]
                    effective_prep = control_v["prepaid"]
        proj_cr += pmf * effective_cr
        proj_prep += pmf * effective_prep
    return {
        "proj_CR": proj_cr,
        "proj_Prepaid": proj_prep,
        "cells_decided": decided,
        "n_cells_total": total,
    }


# `gap_vs_baseline_pp` is computed directly from the two strategies' proj_CR
# (both already pass through V1's threshold filter), so it's simply the positive
# pp gap between baseline's effective CR and the strategy's effective CR.
# Always ≥ 0 because the V1-verdict filter guarantees strategy_proj_CR ≤ baseline_proj_CR.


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


# Headline metric is **Day-91 CR%** = traffic-weighted picked-arm steady-state CR
# evaluated on V1 baseline's day-91 grid (`project_strategy`). Captured in
# `proj_CR%` and `proj_Prepaid%`. This asks: "what CR / Prepaid would V1
# baseline's own data say this strategy's picks earn on day 91?"
#
# V1 baseline's pick is the argmax of threshold-passing arms in its grid, so
# `ΔCR_pp` is ≤ 0 by construction for every other strategy (modulo
# sufficing-guardrail edge cases). `gap_vs_baseline_pp` quantifies the gap.
#
# Experiment cost (exploration drag, harvest concentration, regret) is
# deliberately not measured — Day-91 only.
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
        joint_pmf = archetype.joint_cell_pmf

        baseline_dir = _latest_run(variant_root)
        if baseline_dir is None:
            continue
        baseline_terminal = _terminal_state_from_final_grid(baseline_dir, **proj_kwargs)
        baseline_meta = _meta(baseline_dir)
        baseline_lookup = _load_baseline_grid_lookup(
            baseline_dir,
            optimizing_metric=v1.optimizing_metric,
            sufficing_metric=v1.sufficing_metric,
        )
        proj_kwargs_metric = dict(
            optimizing_metric=v1.optimizing_metric,
            sufficing_metric=v1.sufficing_metric,
            optimizing_threshold=v1.optimizing_threshold,
            sufficing_threshold=v1.sufficing_threshold,
        )
        baseline_proj = project_strategy(baseline_lookup, joint_pmf, baseline_terminal, **proj_kwargs_metric)
        baseline_cr = baseline_proj["proj_CR"]
        baseline_prep = baseline_proj["proj_Prepaid"]
        baseline_proj_cr_pct = baseline_cr * 100
        baseline_proj_prep_pct = baseline_prep * 100
        baseline_days_run = baseline_meta.get("days_run")

        rows.append({
            "variant": v,
            "strategy": "baseline",
            "days_run": baseline_days_run,
            "termination_day": _termination_day_from_daily_summary(baseline_dir),
            "status": baseline_meta.get("status"),
            "cells_decided": f"{baseline_proj['cells_decided']}/{baseline_proj['n_cells_total']}",
            "proj_CR%": round(baseline_proj_cr_pct, 4),
            "proj_Prepaid%": round(baseline_proj_prep_pct, 4),
            "ΔCR_pp": 0.0,
            "ΔPrepaid_pp": 0.0,
            "gap_vs_baseline_pp": 0.0,
        })

        for strat in STRATEGIES[1:]:
            rule_dir = _latest_run(variant_root / strat)
            if rule_dir is None:
                continue
            rule_terminal = _terminal_state_from_final_grid(rule_dir, **proj_kwargs)
            rule_meta = _meta(rule_dir)
            proj = project_strategy(baseline_lookup, joint_pmf, rule_terminal, **proj_kwargs_metric)
            rule_proj_cr_pct = proj["proj_CR"] * 100
            rule_proj_prep_pct = proj["proj_Prepaid"] * 100
            rule_days_run = rule_meta.get("days_run")
            d_cr_pp = (proj["proj_CR"] - baseline_cr) * 100
            d_prep_pp = (proj["proj_Prepaid"] - baseline_prep) * 100
            # `gap_vs_baseline_pp` is the positive gap in the merchant's OPTIMISING
            # metric (the one we rank by). For TMC/Plumgoodness/BLABLIBLU opt=CR;
            # Portronics opt=Prepaid. Both sides go through the V1-verdict filter,
            # so the optimising delta is always ≤ 0 — gap = -Δopt ≥ 0.
            d_opt_pp = d_cr_pp if v1.optimizing_metric == "conversion_rate" else d_prep_pp
            rows.append({
                "variant": v,
                "strategy": strat,
                "days_run": rule_days_run,
                "termination_day": _termination_day_from_daily_summary(rule_dir),
                "status": rule_meta.get("status"),
                "cells_decided": f"{proj['cells_decided']}/{proj['n_cells_total']}",
                "proj_CR%": round(rule_proj_cr_pct, 4),
                "proj_Prepaid%": round(rule_proj_prep_pct, 4),
                "ΔCR_pp": round(d_cr_pp, 4),
                "ΔPrepaid_pp": round(d_prep_pp, 4),
                "gap_vs_baseline_pp": round(max(0.0, -d_opt_pp), 4),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        col_order = [
            "variant", "strategy", "days_run", "termination_day", "status",
            "cells_decided", "proj_CR%", "proj_Prepaid%", "ΔCR_pp", "ΔPrepaid_pp",
            "gap_vs_baseline_pp",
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
    gap_w = _wide(df, "gap_vs_baseline_pp").reset_index()
    decided_w = _wide(df, "cells_decided").reset_index()

    lines: List[str] = []
    lines.append(f"# Net outcome — Day-91 CR / Prepaid — {merchant}")
    lines.append("")
    lines.append("**Headline metric: Day-91 daily CR%** = traffic-weighted picked-arm CR")
    lines.append("for each strategy, looked up against **V1 baseline's day-91 `final_grid`**")
    lines.append("(its uppercase `CR` / `Prepaid` cum-rate columns). Every strategy is evaluated")
    lines.append("against the SAME reference: V1 baseline's own data. Undecided cells project")
    lines.append("to control.")
    lines.append("")
    lines.append("V1 baseline's pick is the argmax of threshold-passing arms in its own grid,")
    lines.append("so `ΔCR_pp` ≤ 0 for every other strategy by construction (sufficing-guardrail")
    lines.append("edge cases aside). `gap_vs_baseline_pp` is the pmf-weighted positive gap from")
    lines.append("baseline's pick — always ≥ 0; zero means the strategy matched baseline's")
    lines.append("verdict cell-for-cell. Experiment cost (exploration drag, harvest concentration)")
    lines.append("is deliberately not measured — this is Day-91 only.")
    lines.append("")
    lines.append("## Days run (lower is faster)")
    lines.append("")
    lines.append(_md(days_w))
    lines.append("")
    lines.append("## Cells decided (terminal at run end)")
    lines.append("")
    lines.append(_md(decided_w))
    lines.append("")
    lines.append("## Day-91 CR% (picked-arm CR on V1 baseline's grid, traffic-weighted)")
    lines.append("")
    lines.append(_md(cr_w))
    lines.append("")
    lines.append("## Day-91 Prepaid% (picked-arm Prepaid on V1 baseline's grid, traffic-weighted)")
    lines.append("")
    lines.append(_md(prep_w))
    lines.append("")
    lines.append("## Day-91 ΔCR (pp) — strategy − V1 baseline, on baseline's grid")
    lines.append("")
    lines.append(_md(dcr_w))
    lines.append("")
    lines.append("## Day-91 ΔPrepaid (pp) — sufficing-metric movement vs baseline")
    lines.append("")
    lines.append(_md(dprep_w))
    lines.append("")
    lines.append("## gap_vs_baseline_pp — pmf-weighted positive CR shortfall vs baseline's pick")
    lines.append("")
    lines.append(_md(gap_w))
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

    print("\n## Day-91 CR% (on V1 baseline's grid)\n")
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
