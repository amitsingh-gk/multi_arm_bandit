"""Per-(variant × rule) performance comparison: days_run, CR%, Prepaid%, deltas vs variant baseline.

For each of the 5 variants, aggregates the day_on_day metrics over the actual run window
(rules that stop early will show fewer days/requests — that's by design) for:
  - V1 baseline run (no rule, 60d)
  - hard_stop, traffic_convergence, long_tail_projection runs

Computes deltas vs the variant's own V1 baseline so the comparison is within-variant
(removes inter-variant noise).

Outputs:
  runs/variants/<m>/_summary/<ts>/rule_performance.csv
  runs/variants/<m>/_summary/<ts>/rule_performance.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config


RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]
from shared.paths import RUN_NAME_PATTERN as TS_PATTERN  # noqa: E402


def _latest_ts_dir(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cs = sorted(p for p in parent.iterdir() if p.is_dir() and TS_PATTERN.match(p.name))
    return cs[-1] if cs else None


def _aggregate(day_on_day_path: Path) -> Dict[str, Any]:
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


def _meta(run_dir: Path) -> Dict[str, Any]:
    return json.loads((run_dir / "meta.json").read_text())


def build_rows(cfg, variants: List[str]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for v in variants:
        variant_root = cfg.variant_runs_dir / v
        baseline_dir = _latest_ts_dir(variant_root)
        if baseline_dir is None:
            continue
        baseline_meta = _meta(baseline_dir)
        baseline_metrics = _aggregate(baseline_dir / "day_on_day.csv")
        baseline_row = {
            "variant": v,
            "scenario": "baseline (no rule)",
            "days_run": baseline_meta.get("days_run"),
            "status": baseline_meta.get("status"),
            **baseline_metrics,
            "ΔCR_pp": 0.0,
            "ΔPrepaid_pp": 0.0,
        }
        rows.append(baseline_row)

        for rule in RULE_NAMES:
            rule_dir = _latest_ts_dir(variant_root / rule)
            if rule_dir is None:
                continue
            rule_meta = _meta(rule_dir)
            rule_metrics = _aggregate(rule_dir / "day_on_day.csv")
            rows.append({
                "variant": v,
                "scenario": rule,
                "days_run": rule_meta.get("days_run"),
                "status": rule_meta.get("status"),
                **rule_metrics,
                "ΔCR_pp": round(rule_metrics["CR%"] - baseline_metrics["CR%"], 4),
                "ΔPrepaid_pp": round(rule_metrics["Prepaid%"] - baseline_metrics["Prepaid%"], 4),
            })
    return pd.DataFrame(rows)


def _wide_table(df: pd.DataFrame, value_col: str) -> pd.DataFrame:
    """Pivot to one-row-per-variant, columns per scenario, for compact viewing."""
    return (df
            .pivot(index="variant", columns="scenario", values=value_col)
            .reindex(columns=["baseline (no rule)"] + RULE_NAMES))


def _df_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(r[c]) if pd.notna(r[c]) else "—" for c in cols) + " |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    args = ap.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    spec = json.loads(cfg.variants_spec_path.read_text())
    variants = [e["name"] for e in spec["variants"]]

    long_df = build_rows(cfg, variants)

    # Wide views for at-a-glance reading
    days_wide = _wide_table(long_df, "days_run").reset_index()
    cr_wide = _wide_table(long_df, "CR%").reset_index()
    prepaid_wide = _wide_table(long_df, "Prepaid%").reset_index()
    dcr_wide = _wide_table(long_df.assign(),  "ΔCR_pp").reset_index()
    dprepaid_wide = _wide_table(long_df, "ΔPrepaid_pp").reset_index()

    from shared.paths import next_run_name
    summary_root = cfg.variant_runs_dir / "_summary"
    summary_root.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(summary_root)
    out_dir = summary_root / ts
    out_dir.mkdir(parents=True, exist_ok=True)
    long_df.to_csv(out_dir / "rule_performance.csv", index=False)

    md: List[str] = []
    md.append(f"# Rule performance — {args.merchant}")
    md.append("")
    md.append("Within-variant comparison: each rule's CR%/Prepaid% vs that variant's no-rule baseline.")
    md.append("`days_run` reflects the actual runtime — rules that terminate early have fewer days of data,")
    md.append("which is the speed half of the speed×quality trade-off.")
    md.append("")
    md.append("## Days run (lower is faster)")
    md.append("")
    md.append(_df_md(days_wide))
    md.append("")
    md.append("## Aggregate CR%")
    md.append("")
    md.append(_df_md(cr_wide))
    md.append("")
    md.append("## Aggregate Prepaid%")
    md.append("")
    md.append(_df_md(prepaid_wide))
    md.append("")
    md.append("## ΔCR (pp) vs variant's own no-rule baseline")
    md.append("")
    md.append(_df_md(dcr_wide))
    md.append("")
    md.append("## ΔPrepaid (pp) vs variant's own no-rule baseline")
    md.append("")
    md.append(_df_md(dprepaid_wide))
    md.append("")
    md.append("## Long form (one row per variant × scenario)")
    md.append("")
    md.append(_df_md(long_df))

    (out_dir / "rule_performance.md").write_text("\n".join(md))

    print("\n## Days run\n")
    print(days_wide.to_string(index=False))
    print("\n## CR%\n")
    print(cr_wide.to_string(index=False))
    print("\n## Prepaid%\n")
    print(prepaid_wide.to_string(index=False))
    print("\n## ΔCR (pp) vs variant's own no-rule baseline\n")
    print(dcr_wide.to_string(index=False))
    print("\n## ΔPrepaid (pp) vs variant's own no-rule baseline\n")
    print(dprepaid_wide.to_string(index=False))
    print(f"\nFiles:")
    print(f"  {(out_dir / 'rule_performance.csv').relative_to(REPO)}")
    print(f"  {(out_dir / 'rule_performance.md').relative_to(REPO)}")


if __name__ == "__main__":
    main()
