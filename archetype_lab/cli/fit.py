"""Fit a merchant archetype from data/<MERCHANT>/{signals,experiment}.csv.

Usage:
    python -m archetype_lab.cli.fit --merchant TMC --name base
    python -m archetype_lab.cli.fit --merchant TMC --name base_no_shrinkage --prior-strength 0

Reads `data/<merchant>/config.json` for merchant_id, name, flag_meanings, and
experiment_end_date. Writes `archetype_lab/archetypes/<merchant_lower>/<name>.json`.
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config
from shared.paths import archetype_path
from archetype_lab.fitting import fit_archetype


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--name", default="base",
                        help="Archetype name; output goes to archetype_lab/archetypes/<merchant>/<name>.json (default: base)")
    parser.add_argument("--prior-strength", type=float, default=0.0,
                        help="Beta-Binomial shrinkage toward merchant-wide. Default 0 (no shrinkage).")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)

    arch = fit_archetype(
        merchant_id=cfg.merchant_id,
        merchant_name=cfg.merchant_name,
        signals_csv=cfg.signals_csv,
        experiment_csv=cfg.experiment_csv,
        flag_meanings=cfg.flag_meanings,
        prior_strength=args.prior_strength,
        experiment_end_date=cfg.experiment_end_date,
    )

    out = archetype_path(REPO, args.merchant, args.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    arch.to_json(out)
    print(f"wrote {out}")
    print(f"  merchant           = {cfg.merchant_name} (id={cfg.merchant_id})")
    print(f"  overlap days       = {arch.provenance['n_overlap_days']}")
    print(f"  daily_total mean   = {arch.daily_total_requests.mean:,.0f}")
    print(f"  daily_total std    = {arch.daily_total_requests.std:,.0f}")
    print(f"  signal_pop  mean   = {arch.daily_signal_population_rate.mean:.3f}")
    print(f"  eligible    mean   = {arch.daily_eligible_among_populated_rate.mean:.3f}")
    print(f"  arms (incl ctrl)   = {len(arch.merchant_wide_action_truth)} (expect 5)")
    print(f"  signal_action prs  = {len(arch.signal_action_truth)} (expect 27 * 5 = 135)")
    print(f"  empirical agg CR   = {arch.provenance['empirical_aggregate_cr']:.4f}")
    fs = arch.fidelity_summary()
    print(f"  fidelity:")
    print(f"    weighted historical fraction = {fs['weighted_historical_fraction']:.3f}")
    print(f"    low-weight pairs (<0.3)      = {fs['low_weight_pairs']} / {fs['n_signal_action_pairs']}")
    print(f"    low-weight traffic share     = {fs['low_weight_traffic_share']:.3f}")


if __name__ == "__main__":
    main()
