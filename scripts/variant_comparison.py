"""Variant comparison sheet: per-cell winners (intended vs V1-decided) + overall metrics deltas vs baseline.

For a given merchant, this:
  1. Locates the most recent baseline run at runs/<merchant>/<ts>/ (TMC base archetype, no variant)
     and the most recent V1-baseline (no-rule) run for each variant under
     runs/variants/<merchant>/<variant>/<ts>/ (skipping the rule subdirs).
  2. Builds two sheets:
       - winners_grid.csv         27 rows × variants. Per cell: intended winner + V1-decided winner.
       - overall_metrics.csv      one row per variant + baseline. CR%, prepaid%, requests, orders, deltas vs baseline.
  3. Prints both as markdown to stdout and writes them to runs/variants/<merchant>/_summary/<ts>/.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from simulator.archetype import Archetype


CONVERGED_TREATMENT_PP = 0.79
CONVERGED_CONTROL_PP = 0.99

from shared.paths import RUN_NAME_PATTERN as TS_PATTERN  # noqa: E402


def _latest_ts_dir(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    candidates = sorted(p for p in parent.iterdir() if p.is_dir() and TS_PATTERN.match(p.name))
    return candidates[-1] if candidates else None


def _terminal_winner(final_grid_path: Path) -> Dict[Tuple[str, str, str], str]:
    """Per-cell terminal winner from final_grid.csv. 'in_progress' if no terminal pp pattern."""
    g = pd.read_csv(final_grid_path, encoding="utf-8-sig")
    out: Dict[Tuple[str, str, str], str] = {}
    for sig, sub in g.groupby(["S1", "S2", "S3"]):
        is_control = (sub["A1"].astype(str) == "control") & (sub["A2"].astype(str) == "control")
        treatments = sub[~is_control]
        control_pp = float(sub[is_control]["population_percentage"].iloc[0]) if is_control.any() else 0.0
        winners = treatments[treatments["population_percentage"] >= CONVERGED_TREATMENT_PP]
        if control_pp >= CONVERGED_CONTROL_PP:
            out[tuple(sig)] = "control,control"
        elif len(winners) >= 1:
            row = winners.iloc[0]
            out[tuple(sig)] = f"{row['A1']},{row['A2']}"
        else:
            out[tuple(sig)] = "in_progress"
    return out


def _parse_variant_intended_winners(archetype_path: Path) -> Dict[Tuple[str, str, str], str]:
    arch = Archetype.from_json(archetype_path)
    raw = arch.provenance.get("variant_winner_per_cell") or {}
    out: Dict[Tuple[str, str, str], str] = {}
    for key, arms in raw.items():
        parts = key.split("|") if "|" in key else key.split(",")
        s1, s2, s3 = [p.strip() for p in parts]
        if isinstance(arms, str):
            a1, a2 = (arms.split("|") if "|" in arms else arms.split(","))
        else:
            a1, a2 = arms
        out[(s1, s2, s3)] = f"{a1},{a2}"
    return out


def _aggregate_metrics(day_on_day_path: Path) -> Dict[str, float]:
    df = pd.read_csv(day_on_day_path, encoding="utf-8-sig")
    requests = int(df["requests"].sum())
    orders = int(df["orders"].sum())
    prepaid_orders = int(df["prepaid_orders"].sum())
    cr = (orders / requests) if requests > 0 else 0.0
    prepaid = (prepaid_orders / orders) if orders > 0 else 0.0
    return {
        "requests": requests,
        "orders": orders,
        "prepaid_orders": prepaid_orders,
        "CR%": round(cr * 100, 4),
        "Prepaid%": round(prepaid * 100, 4),
    }


def build_winners_grid(
    cfg,
    base_run_dir: Path,
    variant_specs: List[Tuple[str, Path, Optional[Path]]],
) -> pd.DataFrame:
    """Cell-by-cell winners. Columns:
      S1, S2, S3,
      baseline_v1_winner,
      <variant>_intended, <variant>_v1_winner   (for each variant, in spec order)
    """
    base_decisions = _terminal_winner(base_run_dir / "final_grid.csv")
    cells = sorted(base_decisions.keys())

    rows: List[Dict[str, Any]] = []
    per_variant_intended: Dict[str, Dict[Tuple[str, str, str], str]] = {}
    per_variant_decided: Dict[str, Dict[Tuple[str, str, str], str]] = {}
    for name, archetype_path, variant_run_dir in variant_specs:
        per_variant_intended[name] = _parse_variant_intended_winners(archetype_path)
        if variant_run_dir is not None:
            per_variant_decided[name] = _terminal_winner(variant_run_dir / "final_grid.csv")
        else:
            per_variant_decided[name] = {}

    for cell in cells:
        row: Dict[str, Any] = {"S1": cell[0], "S2": cell[1], "S3": cell[2]}
        row["baseline_v1_winner"] = base_decisions.get(cell, "in_progress")
        for name, _, _ in variant_specs:
            row[f"{name}_intended"] = per_variant_intended.get(name, {}).get(cell, "—")
            row[f"{name}_v1_winner"] = per_variant_decided.get(name, {}).get(cell, "—")
        rows.append(row)

    return pd.DataFrame(rows)


def build_overall_metrics(
    base_run_dir: Path,
    variant_specs: List[Tuple[str, Path, Optional[Path]]],
) -> pd.DataFrame:
    """One row per scenario (baseline + each variant). Columns: requests, orders, prepaid_orders,
    CR%, Prepaid%, plus deltas vs baseline (in pp for rates, raw count for counts)."""
    base = _aggregate_metrics(base_run_dir / "day_on_day.csv")
    base_row: Dict[str, Any] = {"scenario": "baseline (TMC, no variant)"}
    base_row.update(base)
    base_row["delta_CR_pp"] = 0.0
    base_row["delta_Prepaid_pp"] = 0.0

    rows: List[Dict[str, Any]] = [base_row]
    for name, _archetype_path, variant_run_dir in variant_specs:
        if variant_run_dir is None:
            rows.append({
                "scenario": name,
                "requests": None, "orders": None, "prepaid_orders": None,
                "CR%": None, "Prepaid%": None,
                "delta_CR_pp": None, "delta_Prepaid_pp": None,
            })
            continue
        m = _aggregate_metrics(variant_run_dir / "day_on_day.csv")
        rows.append({
            "scenario": name,
            **m,
            "delta_CR_pp": round(m["CR%"] - base["CR%"], 4),
            "delta_Prepaid_pp": round(m["Prepaid%"] - base["Prepaid%"], 4),
        })
    return pd.DataFrame(rows)


def _df_to_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(r[c]) if pd.notna(r[c]) else "—" for c in cols) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True)
    parser.add_argument("--baseline-run", default=None,
                        help="Override path to the merchant's base baseline run dir. "
                             "Defaults to the most recent under runs/<merchant_lower>/.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    merchant_lower = args.merchant.lower()

    if args.baseline_run is not None:
        base_run_dir = Path(args.baseline_run)
    else:
        base_run_dir = _latest_ts_dir(cfg.runs_dir)
    if base_run_dir is None or not (base_run_dir / "final_grid.csv").exists():
        raise SystemExit(
            f"No base baseline run found for {args.merchant}. Run "
            f"`python scripts/run_baseline.py --merchant {args.merchant}` first."
        )

    # Variant order = order in variants_spec.json (preserves the V1..V5 numbering).
    spec_path = cfg.variants_spec_path
    if not spec_path.exists():
        raise SystemExit(f"Missing {spec_path}. Run scripts/design_variants.py first.")
    spec = json.loads(spec_path.read_text())
    variant_specs: List[Tuple[str, Path, Optional[Path]]] = []
    for entry in spec["variants"]:
        name = entry["name"]
        archetype_path = cfg.variants_dir / f"{name}.json"
        run_dir = _latest_ts_dir(cfg.variant_runs_dir / name)
        if archetype_path.exists():
            variant_specs.append((name, archetype_path, run_dir))

    grid = build_winners_grid(cfg, base_run_dir, variant_specs)
    metrics = build_overall_metrics(base_run_dir, variant_specs)

    from shared.paths import next_run_name
    summary_root = cfg.variant_runs_dir / "_summary"
    summary_root.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(summary_root)
    out_dir = summary_root / ts
    out_dir.mkdir(parents=True, exist_ok=True)

    grid_path = out_dir / "winners_grid.csv"
    metrics_path = out_dir / "overall_metrics.csv"
    grid.to_csv(grid_path, index=False)
    metrics.to_csv(metrics_path, index=False)

    md = []
    md.append(f"# Variant comparison — {args.merchant}")
    md.append("")
    md.append(f"_baseline run: {base_run_dir.relative_to(REPO)}_")
    md.append("")
    md.append("## Overall metrics (variant V1 baseline run, 60 days) vs TMC baseline")
    md.append("")
    md.append(_df_to_md(metrics))
    md.append("")
    md.append("## Winners grid (27 cells × variants)")
    md.append("")
    md.append("`*_intended` = arm the variant was designed to make V1 prefer (ground truth).")
    md.append("`*_v1_winner` = arm V1 actually picked in the 60-day simulator run "
              "(`in_progress` = V1 didn't reach a terminal decision; `control,control` = V1 shipped control).")
    md.append("")
    md.append(_df_to_md(grid))
    md.append("")
    md_path = out_dir / "variant_comparison.md"
    md_path.write_text("\n".join(md))

    # Print to stdout for terminal viewing.
    print("\n## Overall metrics\n")
    print(metrics.to_string(index=False))
    print("\n## Winners grid (head: 10 rows)\n")
    print(grid.head(10).to_string(index=False))
    print(f"\nFull files written:")
    print(f"  {grid_path.relative_to(REPO)}")
    print(f"  {metrics_path.relative_to(REPO)}")
    print(f"  {md_path.relative_to(REPO)}")


if __name__ == "__main__":
    main()
