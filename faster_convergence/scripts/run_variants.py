"""Run one or all variant archetypes for a merchant through V1.

Usage:
    python scripts/run_variants.py --merchant TMC                              # all variants
    python scripts/run_variants.py --merchant TMC --variant uniform_winner_11_lift_2pp
    python scripts/run_variants.py --merchant TMC --max-days 60 --seed 42

Iterates archetypes under `archetype_lab/archetypes/<merchant_lower>/variants/` (or one file
if --variant given). For each: runs `run_simulation` with the merchant's V1
config, writes per-variant output to:

    runs/variants/<merchant_lower>/<variant_name>/<timestamp>/

Variants are synthetic (no prod truth), so `comparison_to_prod` is intentionally
not run. The variant's own `provenance.variant_winner_per_cell` and
`variant_flipped_cells` are the ground truth for downstream convergence-rule scoring.

Sufficing threshold defaults to the merchant's prod V1 sufficing_threshold,
so the baseline column reflects V1's actual deployed behavior on variants
(which, given that variant prepaid is near-flat across arms, will typically
eliminate all treatments and ship control — by design). Override via
--sufficing-threshold to relax or bypass the sufficing gate.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from datetime import datetime, timezone, timedelta, date as date_cls
from pathlib import Path
from typing import List, Optional

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from simulator.archetype import Archetype
from simulator.runner import run_simulation
from simulator.rules import RULE_REGISTRY, ConvergenceRule
from shared.sizes import SIZES, DEFAULT_SIZE, scale_archetype


def _redirect_v1_log(run_dir: Path) -> Path:
    target = run_dir / "mab_optimizer.log"
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, logging.FileHandler):
            root.removeHandler(h)
            h.close()
    fh = logging.FileHandler(target, mode="w")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    fh.setLevel(logging.INFO)
    root.addHandler(fh)
    return target


def _to_signals_json(s1, s2, s3) -> str:
    return json.dumps({"S1": s1, "S2": s2, "S3": s3})


def _to_actions_json(a1, a2) -> str:
    return json.dumps({"A1": a1, "A2": a2})


def _build_day_on_day(metrics_history, *, merchant_id, merchant, experiment_id, start_date) -> pd.DataFrame:
    if not metrics_history:
        return pd.DataFrame(columns=[
            "date", "merchant_id", "merchant", "signals_json", "actions_json",
            "experiment_id", "sp", "population_perc", "requests", "orders",
            "prepaid_orders", "CR%", "Prepaid%",
        ])
    df = pd.concat(metrics_history, ignore_index=True)
    df["date"] = df["day"].map(
        lambda d: (start_date + timedelta(days=int(d) - 1)).strftime("%Y-%m-%d %H:%M:%S")
    )
    df["merchant_id"] = merchant_id
    df["merchant"] = merchant
    df["experiment_id"] = experiment_id
    df["signals_json"] = df.apply(lambda r: _to_signals_json(r["S1"], r["S2"], r["S3"]), axis=1)
    df["actions_json"] = df.apply(lambda r: _to_actions_json(r["A1"], r["A2"]), axis=1)
    is_control = (df["A1"] == "control") & (df["A2"] == "control")
    sp_numeric = pd.to_numeric(df["SP"], errors="coerce").fillna(0.0)
    df["sp"] = sp_numeric.where(~is_control, -1)
    df["population_perc"] = df["population_percentage"]
    df["CR%"] = (df["conversion_rate"] * 100).round(4)
    df["Prepaid%"] = (df["prepaid"] * 100).round(4)
    return df[[
        "date", "merchant_id", "merchant", "signals_json", "actions_json",
        "experiment_id", "sp", "population_perc", "requests", "orders",
        "prepaid_orders", "CR%", "Prepaid%",
    ]].copy()


def _write_daily_summary(audit_log, *, start_date, path: Path) -> None:
    rows = []
    for d in audit_log:
        day = int(d["day"])
        rows.append({
            "day": day,
            "date": (start_date + timedelta(days=day - 1)).strftime("%Y-%m-%d"),
            "total": d["total"],
            "sig_pop": d["sig_pop"],
            "eligible": d["eligible"],
            "metrics_df_rows": d["metrics_df_rows"],
            "status": d["status"],
            "arms_converged_pct": d["arms_converged_pct"],
        })
    pd.DataFrame(rows).to_csv(path, index=False)


def _resolve_variant_paths(variants_dir: Path, requested: str) -> List[Path]:
    if requested == "all":
        paths = sorted(variants_dir.glob("*.json"))
        if not paths:
            raise SystemExit(f"no variants found under {variants_dir}/. "
                             f"Run: python scripts/make_variants.py --merchant <M>")
        return paths
    candidate = variants_dir / f"{requested}.json"
    if not candidate.exists():
        available = sorted(p.stem for p in variants_dir.glob("*.json"))
        raise SystemExit(
            f"variant {requested!r} not found at {candidate}. "
            f"Available: {available}"
        )
    return [candidate]


def _build_rule(name: Optional[str], cfg, sufficing_threshold: float) -> Optional[ConvergenceRule]:
    if name is None:
        return None
    if name not in RULE_REGISTRY:
        raise SystemExit(f"unknown rule {name!r}. Available: {sorted(RULE_REGISTRY)}")
    cls = RULE_REGISTRY[name]
    if name in ("hard_stop", "hard_stop_15d", "hard_stop_7d", "hard_stop_3d"):
        stop_day = {
            "hard_stop": 30,
            "hard_stop_15d": 15,
            "hard_stop_7d": 7,
            "hard_stop_3d": 3,
        }[name]
        return cls(
            stop_day=stop_day,
            optimizing_metric=cfg.v1.optimizing_metric,
            sufficing_metric=cfg.v1.sufficing_metric,
            optimizing_threshold=cfg.v1.optimizing_threshold,
            sufficing_threshold=sufficing_threshold,
        )
    if name == "traffic_convergence":
        return cls(
            threshold=0.7,
            optimizing_metric=cfg.v1.optimizing_metric,
            sufficing_metric=cfg.v1.sufficing_metric,
            optimizing_threshold=cfg.v1.optimizing_threshold,
            sufficing_threshold=sufficing_threshold,
        )
    if name == "long_tail_projection":
        return cls(
            top_n=4,
            optimizing_metric=cfg.v1.optimizing_metric,
            sufficing_metric=cfg.v1.sufficing_metric,
            optimizing_threshold=cfg.v1.optimizing_threshold,
            sufficing_threshold=sufficing_threshold,
        )
    return cls()


def _run_one_variant(
    variant_path: Path,
    *,
    cfg,
    max_days: Optional[int],
    seed: int,
    start_date: date_cls,
    sufficing_threshold: float,
    rule_name: Optional[str] = None,
    eval_horizon: Optional[int] = None,
    size: str = DEFAULT_SIZE,
) -> Path:
    from shared.paths import next_run_name
    variant_name = variant_path.stem
    variant_runs_root = cfg.variant_runs_dir_for(size)
    if rule_name is None:
        parent = variant_runs_root / variant_name
    else:
        parent = variant_runs_root / variant_name / rule_name
    parent.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(parent)
    run_dir = parent / ts
    run_dir.mkdir(parents=True, exist_ok=True)
    rule = _build_rule(rule_name, cfg, sufficing_threshold=sufficing_threshold)

    log_path = _redirect_v1_log(run_dir)
    experiment_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc).isoformat()

    arch_unscaled = Archetype.from_json(variant_path)
    arch = scale_archetype(arch_unscaled, size)
    result = run_simulation(
        archetype=arch,
        max_days=max_days,
        seed=seed,
        spg_path=cfg.spg_csv,
        optimizing_threshold=cfg.v1.optimizing_threshold,
        sufficing_threshold=sufficing_threshold,
        control_population_percentage=cfg.v1.control_population_percentage,
        min_orders_for_convergence=cfg.v1.min_orders_for_convergence,
        optimizing_metric=cfg.v1.optimizing_metric,
        sufficing_metric=cfg.v1.sufficing_metric,
        rule=rule,
        eval_horizon=eval_horizon,
    )
    ended_at = datetime.now(timezone.utc).isoformat()

    day_on_day = _build_day_on_day(
        result["metrics_history"],
        merchant_id=arch.merchant_id,
        merchant=arch.merchant_name,
        experiment_id=experiment_id,
        start_date=start_date,
    )
    day_on_day.to_csv(run_dir / "day_on_day.csv", index=False)
    _write_daily_summary(result["audit_log"], start_date=start_date, path=run_dir / "daily_summary.csv")
    result["final_state"]["grid"].to_csv(run_dir / "final_grid.csv", index=False)

    rule_actions_count = sum(len(a.get("rule_actions", [])) for a in result["audit_log"])
    rule_action_days = [a["day"] for a in result["audit_log"] if a.get("rule_actions")]
    size_prov = arch.provenance.get("size", {})
    meta = {
        "merchant": arch.merchant_name,
        "merchant_id": arch.merchant_id,
        "size": size,
        "size_target_volume": size_prov.get("target_volume"),
        "size_scale_factor": size_prov.get("factor"),
        "variant_name": variant_name,
        "variant_archetype_path": str(variant_path),
        "variant_of": arch.provenance.get("variant_of"),
        "variant_n_flipped_cells": arch.provenance.get("variant_n_flipped_cells"),
        "variant_flipped_cells": arch.provenance.get("variant_flipped_cells"),
        "variant_winner_per_cell": arch.provenance.get("variant_winner_per_cell"),
        "rule_name": rule_name,
        "rule_config": rule.config() if rule is not None else None,
        "rule_actions_count": rule_actions_count,
        "rule_action_first_day": rule_action_days[0] if rule_action_days else None,
        "rule_action_last_day": rule_action_days[-1] if rule_action_days else None,
        "experiment_id": experiment_id,
        "spg_path": str(cfg.spg_csv),
        "start_date": start_date.strftime("%Y-%m-%d"),
        "max_days": max_days,
        "seed": seed,
        "optimizing_threshold": cfg.v1.optimizing_threshold,
        "sufficing_threshold": sufficing_threshold,
        "optimizing_metric": cfg.v1.optimizing_metric,
        "sufficing_metric": cfg.v1.sufficing_metric,
        "min_orders_for_convergence": cfg.v1.min_orders_for_convergence,
        "control_population_percentage": cfg.v1.control_population_percentage,
        "days_run": result["days_run"],
        "termination_day": result.get("termination_day"),
        "status": result["status"],
        "started_at": started_at,
        "ended_at": ended_at,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    rule_tag = f", rule={rule_name}, rule_actions={rule_actions_count}" if rule_name else ""
    print(f"  {variant_name}: status={result['status']}, days_run={result['days_run']}{rule_tag}, dir={run_dir}")
    print(f"    log: {log_path.stat().st_size} bytes")
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--variant", default="all",
                        help="Variant name (e.g. uniform_winner_11_lift_2pp), or 'all' (default).")
    parser.add_argument("--max-days", type=int, default=90,
                        help="Default: 90 days. Pass an explicit integer to extend or shorten; the runner still honors V1 status='completed' as an early exit.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start-date", type=str, default=None,
                        help="ISO date for Day 1. Defaults to merchant's experiment_start_date.")
    parser.add_argument("--rule", type=str, default=None,
                        choices=sorted(RULE_REGISTRY.keys()),
                        help="Optional convergence rule applied after V1.update_arm each day. "
                             "When set, output goes to runs/variants/<m>/<variant>/<rule>/<ts>/.")
    parser.add_argument("--eval-horizon", type=int, default=60,
                        help="Keep simulating until this day even if V1 reports completed, "
                             "so realized post-termination behavior is captured for an "
                             "apples-to-apples fixed-horizon comparison. Distinct from --max-days "
                             "(a hard cap). Default 60.")
    parser.add_argument("--sufficing-threshold", type=float, default=None,
                        help="Sufficing-metric threshold passed to V1 (deployed positive-improvement "
                             "semantics). Defaults to the merchant's prod V1 sufficing_threshold so "
                             "the baseline column reflects real V1 behavior. Pass a small or negative "
                             "value to bypass the sufficing check for testing.")
    parser.add_argument("--size", default=DEFAULT_SIZE, choices=sorted(SIZES),
                        help=f"Merchant-size tier; scales daily volume to a target req/day "
                             f"(small={SIZES['small']:.0f}, medium={SIZES['medium']:.0f}, "
                             f"large={SIZES['large']:.0f}). Default '{DEFAULT_SIZE}' preserves "
                             f"the legacy path runs/<m>/variants/. Other sizes write to "
                             f"runs/<m>/sizes/<size>/variants/.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    start_date = (
        datetime.strptime(args.start_date, "%Y-%m-%d").date()
        if args.start_date is not None else cfg.experiment_start_date
    )
    sufficing_threshold = (
        args.sufficing_threshold
        if args.sufficing_threshold is not None
        else cfg.v1.sufficing_threshold
    )

    if not cfg.variants_dir.exists():
        raise SystemExit(
            f"no variants directory at {cfg.variants_dir}. "
            f"Run: python scripts/make_variants.py --merchant {args.merchant}"
        )

    variant_paths = _resolve_variant_paths(cfg.variants_dir, args.variant)
    print(f"merchant: {args.merchant} ({cfg.merchant_name})")
    rule_label = f", rule={args.rule}" if args.rule else ""
    print(f"running {len(variant_paths)} variant(s) for max_days={args.max_days}, seed={args.seed}{rule_label}")
    print()

    for path in variant_paths:
        _run_one_variant(
            path,
            cfg=cfg,
            max_days=args.max_days,
            seed=args.seed,
            start_date=start_date,
            sufficing_threshold=sufficing_threshold,
            rule_name=args.rule,
            eval_horizon=args.eval_horizon,
            size=args.size,
        )


if __name__ == "__main__":
    main()
