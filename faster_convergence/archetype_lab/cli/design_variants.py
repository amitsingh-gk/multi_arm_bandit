"""Design 5 graded-difficulty variants for a merchant from prod data + write spec + visualization.

Usage:
    python -m archetype_lab.cli.design_variants --merchant TMC

Reads `data/<merchant>/experiment.csv`, computes per-(cell, arm) orders + CR,
and produces a 6-entry spec: an "honest baseline" (V0) + 5 variants graded by
how many cells they flip relative to that baseline. Outputs:

    data/<merchant>/variants_spec.json       (machine-readable for make_variants.py)
    data/<merchant>/variant_winners_grid.csv (human visualization, 27 rows)

Honest baseline (replaces the old highest-CR-regardless-of-sample projection):
For each cell, only arms with `orders >= K` are eligible to be the cell's
winner. K defaults to the merchant's `min_orders_for_convergence`. If no arm
in a cell qualifies, the cell falls back to the merchant-wide best arm. The
projection source is recorded per cell (`cell_observed` vs `merchant_wide_fallback`)
so the user can audit how much of the baseline rests on real data.

Variant ladder (V1..V5 flip a strict prefix of a single, monotone V5 list):

  V1_diff2    2 cells differ from baseline
  V2_diff4    3 cells differ
  V3_diff6    6 cells differ
  V4_diff8    8 cells differ
  V5_diff10  10 cells differ

V1 ⊂ V2 ⊂ V3 ⊂ V4 ⊂ V5 by construction. Cells are picked stratified across
3 volume tiers (high / mid / low, 9 cells each) using a deterministic seed,
and the V5 sequence interleaves tiers so prefix slices stay tier-mixed. Each
flipped cell's new winner is one of the "other treatment" arms (3 candidates,
or 4 if baseline winner is control), cycled in a global round-robin so the
alternates spread across the V5 flip list.

No synthetic uplift is applied. Variants permute the base archetype's
per-(cell, action) observed CR/prepaid by swapping the cell's top-CR arm with
the spec winner — total CR mass per cell is preserved (see archetype_lab.variants).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config


Cell = Tuple[str, str, str]
Arm = Tuple


VARIANT_DIFF_COUNTS: List[Tuple[str, int]] = [
    ("variant_1_diff2", 2),
    ("variant_2_diff4", 3),
    ("variant_3_diff6", 6),
    ("variant_4_diff8", 8),
    ("variant_5_diff10", 10),
]
STRATIFICATION_SEED: int = 0
TREATMENT_ARMS: List[Arm] = [(0, 0), (0, 1), (1, 0), (1, 1)]


def _load_cell_arm_stats(experiment_csv: Path, end_date: date) -> pd.DataFrame:
    """Aggregate prod data to per-(cell, arm) requests / orders / CR over the prod window."""
    df = pd.read_csv(experiment_csv, encoding="utf-8-sig")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df = df[df["date"] <= end_date]
    df = df[df["requests"] > 0]

    def _parse_signals(s: str) -> Cell:
        d = json.loads(s)
        return (d["S1"], d["S2"], d["S3"])

    def _parse_actions(s: str) -> Arm:
        d = json.loads(s)
        a1 = d["A1"] if d["A1"] == "control" else int(d["A1"])
        a2 = d["A2"] if d["A2"] == "control" else int(d["A2"])
        return (a1, a2)

    df["cell"] = df["signals_json"].map(_parse_signals)
    df["arm"] = df["actions_json"].map(_parse_actions)
    g = df.groupby(["cell", "arm"], as_index=False).agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
    )
    g["cr"] = g["orders"] / g["requests"]
    return g


def _merchant_wide_best_arm(stats: pd.DataFrame) -> Arm:
    """Across all cells, the arm with highest aggregate CR. Ties broken by arm tuple order."""
    g = stats.groupby("arm", as_index=False).agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
    )
    g["cr"] = g["orders"] / g["requests"]
    best = g.sort_values(["cr", "arm"], ascending=[False, True]).iloc[0]
    return tuple(best["arm"])


def _baseline_with_per_arm_gate(
    stats: pd.DataFrame,
    K: int,
    mw_best: Arm,
) -> Dict[Cell, Dict[str, object]]:
    """Per cell: pick highest-CR arm among arms with `orders >= K`. Else fall back to mw_best."""
    summary: Dict[Cell, Dict[str, object]] = {}
    for cell, sub in stats.groupby("cell"):
        cell_total_requests = int(sub["requests"].sum())
        cell_total_orders = int(sub["orders"].sum())
        cell_min_orders = int(sub["orders"].min())
        qualifying = sub[sub["orders"] >= K]
        if len(qualifying) > 0:
            best = qualifying.sort_values(["cr", "arm"], ascending=[False, True]).iloc[0]
            winner = tuple(best["arm"])
            picked_cr = float(best["cr"])
            picked_orders = int(best["orders"])
            source = "cell_observed"
        else:
            winner = mw_best
            mw_row = sub[sub["arm"].apply(lambda a: a == mw_best)]
            picked_cr = float(mw_row["cr"].iloc[0]) if len(mw_row) > 0 else float("nan")
            picked_orders = int(mw_row["orders"].iloc[0]) if len(mw_row) > 0 else 0
            source = "merchant_wide_fallback"
        summary[cell] = {
            "cell_total_requests": cell_total_requests,
            "cell_total_orders": cell_total_orders,
            "cell_min_arm_orders": cell_min_orders,
            "qualifying_arm_count": int(len(qualifying)),
            "projection_source": source,
            "baseline_winner": winner,
            "baseline_winner_cr": picked_cr,
            "baseline_winner_orders": picked_orders,
        }
    return summary


def _pick_v5_flip_sequence(
    cell_volume: Dict[Cell, int],
    seed: int,
    total_flips: int = 10,
) -> List[Cell]:
    """Return an ordered list of `total_flips` cells, interleaved across 3 volume tiers.

    Tiers: top third by volume (high), middle third (mid), bottom third (low). Tier
    sizes are n // 3 each, with the remainder pushed to the top tier. Within each
    tier cells are deterministically shuffled by `seed`. The output cycles
    low → mid → high so prefix slices (V1=2, V2=4, ..., V5=10) stay mixed across tiers.
    Caps `total_flips` at `len(cells)` if the merchant has fewer observed cells than
    the requested flip budget.
    """
    sorted_cells = sorted(cell_volume.items(), key=lambda kv: (-kv[1], kv[0]))
    cells_only = [c for c, _ in sorted_cells]
    n = len(cells_only)
    if n == 0:
        raise ValueError("no cells to flip")
    third = n // 3
    high = cells_only[0 : n - 2 * third]   # absorbs the remainder
    mid = cells_only[n - 2 * third : n - third]
    low = cells_only[n - third : n]

    rng = np.random.default_rng(seed)
    rng.shuffle(high)
    rng.shuffle(mid)
    rng.shuffle(low)

    flips = min(total_flips, n)
    queues = {"low": low, "mid": mid, "high": high}
    cycle = ["low", "mid", "high"]
    out: List[Cell] = []
    for i in range(flips):
        bucket = cycle[i % 3]
        while not queues[bucket]:
            bucket = cycle[(cycle.index(bucket) + 1) % 3]
        out.append(queues[bucket].pop(0))
    return out


def _assign_round_robin_arms(
    flipped_cells: List[Cell],
    baseline_winners: Dict[Cell, Arm],
) -> Dict[Cell, Arm]:
    """For each flipped cell, pick a 'different from baseline' arm via round-robin.

    Candidates per cell = sorted({4 treatment arms} \\ {baseline_winners[cell]}). If the
    baseline winner is control, candidates = all 4 treatment arms (no exclusion). A
    single global counter rotates through candidates as we walk `flipped_cells` in
    order, spreading the alternates across the V5 flip list.
    """
    assignments: Dict[Cell, Arm] = {}
    counter = 0
    for cell in flipped_cells:
        baseline = baseline_winners[cell]
        if baseline == ("control", "control"):
            candidates = list(TREATMENT_ARMS)
        else:
            candidates = [a for a in TREATMENT_ARMS if a != baseline]
        candidates.sort()
        assignments[cell] = candidates[counter % len(candidates)]
        counter += 1
    return assignments


def _build_variants(
    baseline: Dict[Cell, Dict[str, object]],
    cells: List[Cell],
    v5_flip_sequence: List[Cell],
    arm_assignments: Dict[Cell, Arm],
) -> List[Dict[str, object]]:
    """6 entries: baseline + V1..V5. Each carries name / label / winners / flipped_cells."""
    baseline_winners = {c: baseline[c]["baseline_winner"] for c in cells}
    out: List[Dict[str, object]] = [{
        "name": "baseline_projected",
        "label": "V0_baseline",
        "winners": dict(baseline_winners),
        "flipped_cells": [],
    }]
    for i, (name, n_flip) in enumerate(VARIANT_DIFF_COUNTS, start=1):
        flipped_subset = list(v5_flip_sequence[:n_flip])
        winners = dict(baseline_winners)
        for c in flipped_subset:
            winners[c] = arm_assignments[c]
        out.append({
            "name": name,
            "label": f"V{i}_diff{n_flip}",
            "winners": winners,
            "flipped_cells": flipped_subset,
        })
    return out


def _arm_to_str(arm: Arm) -> str:
    return f"({arm[0]},{arm[1]})"


def _arm_to_json(arm: Arm) -> List:
    return [arm[0], arm[1]]


def _write_spec(path: Path, variants: List[Dict[str, object]], K: int, seed: int) -> None:
    """Emit data/<merchant>/variants_spec.json with 6 entries (baseline + V1..V5)."""
    out_doc = {
        "_comment": (
            "Each variant has explicit per-cell winners (no '*' default). "
            "Generated by scripts/design_variants.py — re-run that script to refresh. "
            f"Projection per-arm gate K={K}; stratification seed={seed}."
        ),
        "variants": [],
    }
    for v in variants:
        winners_json = {
            ",".join(cell): _arm_to_json(arm)
            for cell, arm in sorted(v["winners"].items())
        }
        out_doc["variants"].append({
            "name": v["name"],
            "winners": winners_json,
            "provenance": {
                "K": K,
                "n_flipped_cells": len(v["flipped_cells"]),
                "flipped_cells": [",".join(c) for c in v["flipped_cells"]],
                "stratification_seed": seed,
            },
        })
    path.write_text(json.dumps(out_doc, indent=2))


def _write_grid(
    path: Path,
    cells: List[Cell],
    baseline: Dict[Cell, Dict[str, object]],
    variants: List[Dict[str, object]],
) -> None:
    """Emit data/<merchant>/variant_winners_grid.csv — 27 rows, one per cell."""
    cell_flipped_in: Dict[Cell, List[str]] = {c: [] for c in cells}
    for v in variants:
        if v["name"] == "baseline_projected":
            continue
        for c in v["flipped_cells"]:
            cell_flipped_in[c].append(v["label"])

    fieldnames = [
        "S1", "S2", "S3",
        "cell_total_requests", "cell_total_orders", "cell_min_arm_orders",
        "qualifying_arm_count", "projection_source",
        "baseline_winner_cr", "baseline_winner_orders",
    ]
    fieldnames.extend(v["label"] for v in variants)
    fieldnames.append("flipped_in")

    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for cell in cells:
            b = baseline[cell]
            cr = b["baseline_winner_cr"]
            row = {
                "S1": cell[0], "S2": cell[1], "S3": cell[2],
                "cell_total_requests": b["cell_total_requests"],
                "cell_total_orders": b["cell_total_orders"],
                "cell_min_arm_orders": b["cell_min_arm_orders"],
                "qualifying_arm_count": b["qualifying_arm_count"],
                "projection_source": b["projection_source"],
                "baseline_winner_cr": "" if pd.isna(cr) else round(cr, 4),
                "baseline_winner_orders": b["baseline_winner_orders"],
            }
            for v in variants:
                row[v["label"]] = _arm_to_str(v["winners"][cell])
            row["flipped_in"] = ",".join(cell_flipped_in[cell])
            w.writerow(row)


def _check_monotone_ladder(variants: List[Dict[str, object]]) -> None:
    """V_k flipped subset must be a prefix of V_{k+1}'s, otherwise the ladder isn't graded."""
    prev: List[Cell] = []
    for v in variants[1:]:
        flipped = list(v["flipped_cells"])
        if flipped[:len(prev)] != prev:
            raise AssertionError(f"non-monotonic ladder at {v['name']}: {flipped} does not prefix-extend {prev}")
        prev = flipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--K", type=int, default=None,
                        help="Per-arm sample gate. Defaults to merchant's min_orders_for_convergence.")
    parser.add_argument("--seed", type=int, default=STRATIFICATION_SEED,
                        help=f"Stratification seed for tier shuffles (default {STRATIFICATION_SEED}).")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    K = args.K if args.K is not None else cfg.v1.min_orders_for_convergence

    stats = _load_cell_arm_stats(cfg.experiment_csv, cfg.experiment_end_date)
    cells = sorted(stats["cell"].unique().tolist())
    if len(cells) == 0:
        raise SystemExit("no cells found in experiment data")
    if len(cells) != 27:
        print(f"  note: experiment data has {len(cells)} of the 27 canonical cells — "
              f"variants will design over the observed subset")

    mw_best = _merchant_wide_best_arm(stats)
    baseline = _baseline_with_per_arm_gate(stats, K, mw_best)

    cell_volume = {c: int(baseline[c]["cell_total_requests"]) for c in cells}
    v5_flip_sequence = _pick_v5_flip_sequence(cell_volume, args.seed, total_flips=10)
    baseline_winners = {c: baseline[c]["baseline_winner"] for c in cells}
    arm_assignments = _assign_round_robin_arms(v5_flip_sequence, baseline_winners)

    variants = _build_variants(baseline, cells, v5_flip_sequence, arm_assignments)
    _check_monotone_ladder(variants)

    spec_path = cfg.variants_spec_path
    grid_path = cfg.merchant_dir / "variant_winners_grid.csv"
    _write_spec(spec_path, variants, K, args.seed)
    _write_grid(grid_path, cells, baseline, variants)

    n_observed = sum(1 for c in cells if baseline[c]["projection_source"] == "cell_observed")
    n_fallback = len(cells) - n_observed
    print(f"merchant: {args.merchant} ({cfg.merchant_name})")
    print(f"  experiment window: {cfg.experiment_start_date} → {cfg.experiment_end_date}")
    print(f"  K (per-arm sample gate): {K}")
    print(f"  merchant-wide best arm: {_arm_to_str(mw_best)}")
    print(f"  cells with cell-observed winner: {n_observed}/{len(cells)}")
    print(f"  cells in merchant-wide fallback: {n_fallback}/{len(cells)}")
    print()

    for v in variants:
        flip_count = len(v["flipped_cells"])
        flip_arms = Counter(_arm_to_str(v["winners"][c]) for c in v["flipped_cells"])
        flip_desc = ", ".join(f"{a}×{n}" for a, n in flip_arms.most_common()) or "(none)"
        print(f"  {v['label']:14s}  flipped={flip_count:>2}  alt-arms: {flip_desc}")

    v5_flip_arms = [arm_assignments[c] for c in v5_flip_sequence]
    distinct_arms = sorted({_arm_to_str(a) for a in v5_flip_arms})
    print()
    print(f"  V5 alternate-arm coverage: {len(distinct_arms)} distinct arms across 10 flips → {distinct_arms}")
    print()
    print(f"wrote spec: {spec_path}")
    print(f"wrote grid: {grid_path}")
    print()
    print(f"next: python scripts/make_variants.py --merchant {args.merchant} --force")


if __name__ == "__main__":
    main()
