"""Cross-strategy convergence-similarity matrix.

For each (variant × cell), reads the terminal winner produced by every strategy
(baseline + 6 rules) and the variant's ground-truth winner. Emits a per-cell
matrix and headline agreement stats.

Strategies covered:
  - baseline (V1 alone, no rule)
  - hard_stop, hard_stop_15d, hard_stop_7d, hard_stop_3d
  - traffic_convergence
  - long_tail_projection

`full_agreement` per cell = every strategy decided AND every decided winner
matches the variant's ground-truth winner (a correctness measurement).
`all_strategies_unanimous` per cell = every strategy decided AND all picked
the same winner (a coherence measurement, may be unanimous-wrong).

Outputs to runs/<m_lower>/variants/_summary/<ts>/:
  - convergence_similarity.csv  (one row per variant × cell, columns per strategy)
  - convergence_similarity.md   (headline + per-variant agreement tables)
"""
from __future__ import annotations

import argparse
import json
import sys
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from scripts.compare_rule_to_baseline import (
    _ground_truth_winners,
    _terminal_state_from_final_grid,
    _winner_to_str,
)
from shared.paths import RUN_NAME_PATTERN, next_run_name
from shared.sizes import SIZES, DEFAULT_SIZE

STRATEGIES = ["baseline", "hard_stop", "hard_stop_15d", "hard_stop_7d", "hard_stop_3d", "traffic_convergence", "long_tail_projection"]


def _latest_run(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cands = [p for p in parent.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name)]
    return sorted(cands)[-1] if cands else None


def _strategy_dirs(variant_root: Path) -> Dict[str, Optional[Path]]:
    out: Dict[str, Optional[Path]] = {}
    out["baseline"] = _latest_run(variant_root)
    for r in STRATEGIES[1:]:
        out[r] = _latest_run(variant_root / r)
    return out


def _winner_or_progress(terminal_state: Dict[str, Any]) -> str:
    if terminal_state["state"] == "in_progress" or terminal_state["winner"] is None:
        return "in_progress"
    return _winner_to_str(terminal_state["winner"])


def build_matrix(cfg, variants: List[str], size: str = DEFAULT_SIZE) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    v1 = cfg.v1
    variants_root = cfg.variant_runs_dir_for(size)
    for v in variants:
        variant_root = variants_root / v
        archetype_path = cfg.variants_dir / f"{v}.json"
        if not archetype_path.exists():
            continue
        truth = _ground_truth_winners(archetype_path)
        dirs = _strategy_dirs(variant_root)
        per_strategy_terminal: Dict[str, Dict[Tuple[str, str, str], Dict[str, Any]]] = {}
        per_strategy_natural: Dict[str, Dict[Tuple[str, str, str], Dict[str, Any]]] = {}
        for strat, d in dirs.items():
            if d is None:
                per_strategy_terminal[strat] = {}
                per_strategy_natural[strat] = {}
                continue
            # Natural terminal state (no projection) — used to flag projected cells.
            per_strategy_natural[strat] = _terminal_state_from_final_grid(d)
            # Projected terminal state — undecided cells get a forced V1-threshold winner.
            per_strategy_terminal[strat] = _terminal_state_from_final_grid(
                d,
                project_undecided=True,
                optimizing_metric=v1.optimizing_metric,
                sufficing_metric=v1.sufficing_metric,
                optimizing_threshold=v1.optimizing_threshold,
                sufficing_threshold=v1.sufficing_threshold,
            )

        cells = sorted(truth.keys())
        for sig in cells:
            row: Dict[str, Any] = {"variant": v, "S1": sig[0], "S2": sig[1], "S3": sig[2]}
            winners_decided: List[str] = []
            for strat in STRATEGIES:
                term = per_strategy_terminal[strat].get(sig, {"state": "in_progress", "winner": None})
                w = _winner_or_progress(term)
                row[strat] = w
                # Was this cell naturally decided, or projected?
                nat = per_strategy_natural[strat].get(sig, {"state": "in_progress", "winner": None})
                row[f"{strat}_projected"] = (
                    nat["state"] == "in_progress" and term["state"] != "in_progress"
                )
                if w != "in_progress":
                    winners_decided.append(w)
            gt_str = f"{truth[sig][0]},{truth[sig][1]}"
            row["ground_truth"] = gt_str
            row["n_decided"] = len(winners_decided)
            row["n_unique_winners_among_decided"] = len(set(winners_decided))
            # full_agreement: every strategy decided AND every decided winner matches ground truth.
            # This is a correctness measurement — "all rules got the right answer on this cell."
            row["full_agreement"] = (
                row["n_decided"] == len(STRATEGIES)
                and all(row[s] == gt_str for s in STRATEGIES)
            )
            # all_strategies_unanimous: every strategy decided AND all picked the same winner
            # (whether or not it's right). Useful as a coherence signal.
            row["all_strategies_unanimous"] = (
                row["n_decided"] == len(STRATEGIES) and row["n_unique_winners_among_decided"] == 1
            )
            rows.append(row)
    return pd.DataFrame(rows)


def _agreement_with_baseline(df: pd.DataFrame, strat: str) -> Tuple[int, int, float]:
    """Cells where strategy winner == baseline winner, among cells both decided."""
    mask = (df["baseline"] != "in_progress") & (df[strat] != "in_progress")
    both = df[mask]
    if len(both) == 0:
        return 0, 0, 0.0
    match = int((both[strat] == both["baseline"]).sum())
    return match, len(both), match / len(both)


def _truth_match(df: pd.DataFrame, strat: str) -> Tuple[int, int]:
    """Cells where strategy winner == ground truth, out of total cells."""
    mask = df[strat] != "in_progress"
    decided = df[mask]
    if len(decided) == 0:
        return 0, len(df)
    match = int((decided[strat] == decided["ground_truth"]).sum())
    return match, len(df)


def _pairwise_disagreement(df: pd.DataFrame) -> pd.DataFrame:
    """Symmetric matrix: disagreements between strategy_i and strategy_j among both-decided cells."""
    out: Dict[str, Dict[str, str]] = {s: {} for s in STRATEGIES}
    for s in STRATEGIES:
        out[s][s] = "—"
    for a, b in combinations(STRATEGIES, 2):
        mask = (df[a] != "in_progress") & (df[b] != "in_progress")
        sub = df[mask]
        n_disagree = int((sub[a] != sub[b]).sum())
        n_both = len(sub)
        cell = f"{n_disagree}/{n_both}" if n_both else "0/0"
        out[a][b] = cell
        out[b][a] = cell
    return pd.DataFrame(out).T[STRATEGIES]


def _md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(r[c]) if pd.notna(r[c]) else "—" for c in cols) + " |")
    return "\n".join(lines)


def write_markdown(df: pd.DataFrame, merchant: str, out_path: Path) -> None:
    variants = sorted(df["variant"].unique())
    lines: List[str] = []
    lines.append(f"# Convergence similarity — {merchant}")
    lines.append("")
    lines.append("For each cell, the terminal winner each strategy picked. `in_progress` means the strategy")
    lines.append("did not converge that cell within its run window.")
    lines.append("")

    lines.append("## Per-variant agreement with baseline (rule winner == baseline winner among both-decided)")
    lines.append("")
    rows: List[Dict[str, Any]] = []
    for v in variants:
        sub = df[df["variant"] == v]
        row: Dict[str, Any] = {"variant": v}
        for strat in STRATEGIES[1:]:
            match, n, _ = _agreement_with_baseline(sub, strat)
            row[strat] = f"{match}/{n}" if n else "0/0"
        rows.append(row)
    lines.append(_md_table(pd.DataFrame(rows)))
    lines.append("")

    lines.append("## Per-variant truth-match (strategy winner == ground truth) — out of 27")
    lines.append("")
    rows = []
    for v in variants:
        sub = df[df["variant"] == v]
        row = {"variant": v}
        for strat in STRATEGIES:
            match, total = _truth_match(sub, strat)
            row[strat] = f"{match}/{total}"
        rows.append(row)
    lines.append(_md_table(pd.DataFrame(rows)))
    lines.append("")

    lines.append(f"## Full-agreement rate (all {len(STRATEGIES)} strategies decided + every winner matches ground truth) per variant")
    lines.append("")
    rows = []
    for v in variants:
        sub = df[df["variant"] == v]
        full = int(sub["full_agreement"].sum())
        rows.append({"variant": v, "full_agreement_cells": f"{full}/{len(sub)}"})
    lines.append(_md_table(pd.DataFrame(rows)))
    lines.append("")

    lines.append("## Pairwise disagreement matrix — cells decided by both strategies, count where they differ")
    lines.append("")
    lines.append("Aggregated across all variants. Lower is more agreement.")
    lines.append("")
    pw = _pairwise_disagreement(df)
    pw_md = pw.copy()
    pw_md.index.name = "strategy"
    pw_md = pw_md.reset_index()
    lines.append(_md_table(pw_md))
    lines.append("")

    lines.append("## In_progress counts per strategy (cells the strategy never decided)")
    lines.append("")
    rows = []
    for v in variants:
        sub = df[df["variant"] == v]
        row = {"variant": v}
        for strat in STRATEGIES:
            ip = int((sub[strat] == "in_progress").sum())
            row[strat] = f"{ip}/{len(sub)}"
        rows.append(row)
    lines.append(_md_table(pd.DataFrame(rows)))
    lines.append("")
    lines.append(f"See `convergence_similarity.csv` for the full {len(df)}-row per-cell matrix.")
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

    df = build_matrix(cfg, variants, size=args.size)

    summary_root = cfg.variant_runs_dir_for(args.size) / "_summary"
    summary_root.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(summary_root)
    out_dir = summary_root / ts
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "convergence_similarity.csv"
    md_path = out_dir / "convergence_similarity.md"
    df.to_csv(csv_path, index=False)
    write_markdown(df, args.merchant, md_path)

    print(f"\nFiles:")
    print(f"  {csv_path.relative_to(REPO)}")
    print(f"  {md_path.relative_to(REPO)}")
    print("\n=== headline ===")
    for v in sorted(df["variant"].unique()):
        sub = df[df["variant"] == v]
        full = int(sub["full_agreement"].sum())
        print(f"  {v}: full_agreement {full}/{len(sub)}")


if __name__ == "__main__":
    main()
