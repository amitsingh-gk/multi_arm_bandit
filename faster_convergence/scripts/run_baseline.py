"""Run the baseline simulation for a merchant end-to-end against V1.

Usage:
    python scripts/run_baseline.py --merchant TMC
    python scripts/run_baseline.py --merchant TMC --max-days 30 --seed 42
    python scripts/run_baseline.py --merchant PlumGoodness --start-date 2026-04-01

Reads `data/<merchant>/config.json` for V1 prod settings, the SPG csv from the
same folder, and the fitted archetype from `archetype_lab/archetypes/<merchant_lower>/base.json`.
Persists per-run output to `runs/<merchant_lower>/<timestamp>/` and auto-runs
the comparison vs the merchant's prod day-on-day file.

Outputs per run:
  - day_on_day.csv       per-day per-arm metrics in prod schema.
  - daily_summary.csv    one row per day (volumes, status, convergence pct).
  - final_grid.csv       V1's final grid (135 rows: 27 cells × 5 arms).
  - meta.json            run config + status + timestamps + experiment_id.
  - mab_optimizer.log    V1's logger output for this run only.
  - comparison_to_prod.{csv,md}  auto-generated sim-vs-prod tables.
"""
import argparse
import json
import logging
import sys
import uuid
from datetime import datetime, timezone, timedelta, date as date_cls
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from simulator.archetype import Archetype
from simulator.runner import run_simulation
from scripts.compare_to_prod import compare_run_to_prod
from shared.sizes import SIZES, DEFAULT_SIZE, scale_archetype


def _redirect_v1_log(run_dir: Path) -> Path:
    """Point the root logger's FileHandler at the run dir; return the new log path."""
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


def _build_day_on_day(
    metrics_history,
    *,
    merchant_id: int,
    merchant: str,
    experiment_id: str,
    start_date: date_cls,
) -> pd.DataFrame:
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
    df["signals_json"] = df.apply(
        lambda r: _to_signals_json(r["S1"], r["S2"], r["S3"]), axis=1
    )
    df["actions_json"] = df.apply(
        lambda r: _to_actions_json(r["A1"], r["A2"]), axis=1
    )
    is_control = (df["A1"] == "control") & (df["A2"] == "control")
    sp_numeric = pd.to_numeric(df["SP"], errors="coerce").fillna(0.0)
    df["sp"] = sp_numeric.where(~is_control, -1)
    df["population_perc"] = df["population_percentage"]
    df["CR%"] = (df["conversion_rate"] * 100).round(4)
    df["Prepaid%"] = (df["prepaid"] * 100).round(4)
    out = df[[
        "date", "merchant_id", "merchant", "signals_json", "actions_json",
        "experiment_id", "sp", "population_perc", "requests", "orders",
        "prepaid_orders", "CR%", "Prepaid%",
    ]].copy()
    return out


def _write_daily_summary(audit_log, *, start_date: date_cls, path: Path) -> None:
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--max-days", type=int, default=90,
                        help="Default: 90 days. Pass an explicit integer to extend or shorten; the runner still honors V1 status='completed' as an early exit.")
    parser.add_argument("--eval-horizon", type=int, default=None,
                        help="If set, keep simulating past V1's status='completed' until this day "
                             "(e.g. 90) so realized post-termination behavior is captured. Required "
                             "for apples-to-apples day-91 cum-CR comparisons against convergence rules "
                             "that exit early. Default None = exit at completion.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--archetype", type=Path, default=None,
                        help="Override archetype path. Defaults to archetype_lab/archetypes/<merchant_lower>/base.json.")
    parser.add_argument("--spg", type=Path, default=None,
                        help="Override SPG csv path. Defaults to data/<merchant>/spg.csv.")
    parser.add_argument("--optimizing-threshold", type=float, default=None,
                        help="Override merchant V1 optimizing_threshold from config.")
    parser.add_argument("--sufficing-threshold", type=float, default=None,
                        help="Override merchant V1 sufficing_threshold from config.")
    parser.add_argument("--start-date", type=str, default=None,
                        help="ISO date for Day 1. Defaults to merchant's experiment_start_date.")
    parser.add_argument("--no-compare", action="store_true",
                        help="Skip auto-comparison vs prod (e.g. for synthetic merchants with no prod truth).")
    parser.add_argument("--size", default=DEFAULT_SIZE, choices=sorted(SIZES),
                        help=f"Merchant-size tier; scales daily volume to a target req/day "
                             f"(small={SIZES['small']:.0f}, medium={SIZES['medium']:.0f}, "
                             f"large={SIZES['large']:.0f}). Default '{DEFAULT_SIZE}' preserves "
                             f"the legacy path runs/<m>/base/baseline/. Other sizes write to "
                             f"runs/<m>/sizes/<size>/base/baseline/.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    archetype_path = args.archetype if args.archetype is not None else cfg.archetype_path
    spg_path = args.spg if args.spg is not None else cfg.spg_csv
    optimizing_threshold = (
        args.optimizing_threshold if args.optimizing_threshold is not None
        else cfg.v1.optimizing_threshold
    )
    sufficing_threshold = (
        args.sufficing_threshold if args.sufficing_threshold is not None
        else cfg.v1.sufficing_threshold
    )
    start_date = (
        datetime.strptime(args.start_date, "%Y-%m-%d").date()
        if args.start_date is not None else cfg.experiment_start_date
    )

    if not archetype_path.exists():
        raise SystemExit(
            f"missing archetype {archetype_path}. "
            f"Run: python scripts/fit_archetype.py --merchant {args.merchant}"
        )

    from shared.paths import next_run_name
    runs_root = cfg.runs_dir_for(args.size)
    runs_root.mkdir(parents=True, exist_ok=True)
    ts = next_run_name(runs_root)
    run_dir = runs_root / ts
    run_dir.mkdir(parents=True, exist_ok=True)

    log_path = _redirect_v1_log(run_dir)
    experiment_id = str(uuid.uuid4())

    started_at = datetime.now(timezone.utc).isoformat()
    arch_unscaled = Archetype.from_json(archetype_path)
    arch = scale_archetype(arch_unscaled, args.size)
    result = run_simulation(
        archetype=arch,
        max_days=args.max_days,
        seed=args.seed,
        spg_path=spg_path,
        optimizing_threshold=optimizing_threshold,
        sufficing_threshold=sufficing_threshold,
        control_population_percentage=cfg.v1.control_population_percentage,
        min_orders_for_convergence=cfg.v1.min_orders_for_convergence,
        optimizing_metric=cfg.v1.optimizing_metric,
        sufficing_metric=cfg.v1.sufficing_metric,
        eval_horizon=args.eval_horizon,
    )
    ended_at = datetime.now(timezone.utc).isoformat()

    day_on_day = _build_day_on_day(
        result["metrics_history"],
        merchant_id=arch.merchant_id,
        merchant=arch.merchant_name,
        experiment_id=experiment_id,
        start_date=start_date,
    )
    day_on_day_csv = run_dir / "day_on_day.csv"
    day_on_day.to_csv(day_on_day_csv, index=False)

    daily_summary_csv = run_dir / "daily_summary.csv"
    _write_daily_summary(result["audit_log"], start_date=start_date, path=daily_summary_csv)

    final_grid_csv = run_dir / "final_grid.csv"
    result["final_state"]["grid"].to_csv(final_grid_csv, index=False)

    size_prov = arch.provenance.get("size", {})
    meta = {
        "merchant": arch.merchant_name,
        "merchant_id": arch.merchant_id,
        "size": args.size,
        "size_target_volume": size_prov.get("target_volume"),
        "size_scale_factor": size_prov.get("factor"),
        "experiment_id": experiment_id,
        "archetype_path": str(archetype_path),
        "spg_path": str(spg_path),
        "start_date": start_date.strftime("%Y-%m-%d"),
        "max_days": args.max_days,
        "seed": args.seed,
        "optimizing_threshold": optimizing_threshold,
        "sufficing_threshold": sufficing_threshold,
        "optimizing_metric": cfg.v1.optimizing_metric,
        "sufficing_metric": cfg.v1.sufficing_metric,
        "min_orders_for_convergence": cfg.v1.min_orders_for_convergence,
        "control_population_percentage": cfg.v1.control_population_percentage,
        "days_run": result["days_run"],
        "status": result["status"],
        "started_at": started_at,
        "ended_at": ended_at,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    print(f"run dir: {run_dir}")
    print(f"  day_on_day.csv    ({len(day_on_day)} rows over {result['days_run']} days)")
    print(f"  daily_summary.csv ({result['days_run']} rows)")
    print(f"  final_grid.csv    ({len(result['final_state']['grid'])} rows)")
    print(f"  meta.json         (status={result['status']}, experiment_id={experiment_id})")
    print(f"  mab_optimizer.log ({log_path.stat().st_size} bytes)")

    if args.no_compare:
        return

    overall, per_arm, _per_cell, per_pair_summary, decision_parity = compare_run_to_prod(
        run_dir,
        prod_csv=cfg.experiment_csv,
        experiment_end_date=cfg.experiment_end_date,
    )
    print()
    print("=== sim vs prod (overall) ===")
    print(overall.to_string(index=False))
    print()
    print("=== sim vs prod (per arm) ===")
    print(per_arm[["A1", "A2", "share_prod", "share_sim", "CR_prod", "CR_sim", "CR_delta", "pass"]].to_string(index=False))
    print()
    print("=== per (cell, arm) summary ===")
    print(per_pair_summary.to_string(index=False))
    print()
    print("=== decision parity (V1 decisions: prod vs sim) ===")
    interesting = decision_parity[
        decision_parity["prod_state"].ne("in_progress")
        | decision_parity["sim_state"].ne("in_progress")
    ]
    if interesting.empty:
        print("  (no cells reached convergence in either prod or sim within the window)")
    else:
        cols = ["S1", "S2", "S3", "prod_state", "sim_state",
                "prod_converged", "sim_converged",
                "prod_winner", "sim_winner", "state_match", "winner_match"]
        print(interesting[cols].to_string(index=False))
    converged_in_both = decision_parity[
        decision_parity["prod_state"].ne("in_progress")
        & decision_parity["sim_state"].ne("in_progress")
    ]
    n_both = len(converged_in_both)
    n_state_match_both = int(converged_in_both["state_match"].sum()) if n_both else 0
    n_winner_match_both = int(converged_in_both["winner_match"].sum()) if n_both else 0
    converged_only_prod = decision_parity[
        decision_parity["prod_state"].ne("in_progress")
        & decision_parity["sim_state"].eq("in_progress")
    ]
    converged_only_sim = decision_parity[
        decision_parity["prod_state"].eq("in_progress")
        & decision_parity["sim_state"].ne("in_progress")
    ]
    n_pass_overall = int(overall["pass"].sum())
    n_pass_per_arm = int(per_arm["pass"].sum())
    pairs_within_2pp = int(per_pair_summary.loc[
        per_pair_summary["metric"] == "pairs_within_2pp", "value"
    ].iloc[0])
    print()
    print(
        f"PASS — overall {n_pass_overall}/{len(overall)}, "
        f"per_arm {n_pass_per_arm}/{len(per_arm)}, "
        f"per-(cell,arm) within ±2pp: {pairs_within_2pp}/135"
    )
    print(
        f"DECISION PARITY — converged in both: {n_both}/27, "
        f"state match (among both): {n_state_match_both}/{n_both if n_both else '-'}, "
        f"winner match (among both): {n_winner_match_both}/{n_both if n_both else '-'}, "
        f"converged only in prod: {len(converged_only_prod)}, "
        f"only in sim: {len(converged_only_sim)}"
    )


if __name__ == "__main__":
    main()
