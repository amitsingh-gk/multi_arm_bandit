"""Compare a simulator run's day_on_day.csv against the merchant's prod day-on-day file.

Restricts both sides to the prod experiment window (the merchant's
experiment_end_date in config.json), since prod exports often pad later days
with identical static rows.

Emits five tables (overall / per-arm / per-cell / per-(cell,arm) summary /
decision parity) to:
  - <run_dir>/comparison_to_prod.csv  (all tables in one long-form file)
  - <run_dir>/comparison_to_prod.md   (markdown for human reading)

Tolerances (PASS if within):
  - Aggregate CR delta:           ±2pp
  - Aggregate Prepaid rate delta: ±2pp
  - Traffic share delta:          ±3pp
"""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config

CR_TOL = 0.02
PREPAID_TOL = 0.02
SHARE_TOL = 0.03


def _parse_actions(s: str):
    d = json.loads(s)
    return (str(d["A1"]), str(d["A2"]))


def _parse_signals(s: str):
    d = json.loads(s)
    return (d["S1"], d["S2"], d["S3"])


def _normalize(label: str) -> str:
    return {
        "high": "H", "low": "L", "medium": "M",
        "High Risk": "H", "Medium Risk": "M", "Low Risk": "L",
    }.get(label, label)


def _load_prod(path: Path, end_date: Optional[date]) -> pd.DataFrame:
    """Read the prod day-on-day csv and emit a clean frame ready for aggregation.

    Normalizes prod's label vocabulary ('low'/'high'/'Low Risk'/...) to the
    H/M/L tokens the simulator uses, so per-cell joins line up.
    """
    df = pd.read_csv(path, encoding="utf-8-sig")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if end_date is not None:
        df = df[df["date"] <= end_date]
    sigs = df["signals_json"].map(_parse_signals)
    acts = df["actions_json"].map(_parse_actions)
    out = pd.DataFrame({
        "date": df["date"],
        "S1": sigs.map(lambda t: _normalize(t[0])),
        "S2": sigs.map(lambda t: _normalize(t[1])),
        "S3": sigs.map(lambda t: _normalize(t[2])),
        "A1": acts.map(lambda t: t[0]),
        "A2": acts.map(lambda t: t[1]),
        "requests": df["requests"].astype(int),
        "orders": df["orders"].astype(int),
        "prepaid_orders": df["prepaid_orders"].astype(int),
        "population_perc": df["population_perc"].astype(float),
    })
    return out


def _load_sim(path: Path, end_date: Optional[date]) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if end_date is not None:
        df = df[df["date"] <= end_date]
    sigs = df["signals_json"].map(_parse_signals)
    acts = df["actions_json"].map(_parse_actions)
    out = pd.DataFrame({
        "date": df["date"],
        "S1": sigs.map(lambda t: t[0]),
        "S2": sigs.map(lambda t: t[1]),
        "S3": sigs.map(lambda t: t[2]),
        "A1": acts.map(lambda t: t[0]),
        "A2": acts.map(lambda t: t[1]),
        "requests": df["requests"].astype(int),
        "orders": df["orders"].astype(int),
        "prepaid_orders": df["prepaid_orders"].astype(int),
        "population_perc": df["population_perc"].astype(float),
    })
    return out


def _aggregate(df: pd.DataFrame, group_cols: List[str]) -> pd.DataFrame:
    if not group_cols:
        agg = pd.DataFrame([{
            "requests": df["requests"].sum(),
            "orders": df["orders"].sum(),
            "prepaid_orders": df["prepaid_orders"].sum(),
        }])
    else:
        agg = df.groupby(group_cols, as_index=False).agg(
            requests=("requests", "sum"),
            orders=("orders", "sum"),
            prepaid_orders=("prepaid_orders", "sum"),
        )
    agg["CR"] = agg["orders"] / agg["requests"].replace(0, pd.NA)
    agg["Prepaid"] = agg["prepaid_orders"] / agg["orders"].replace(0, pd.NA)
    return agg.fillna(0.0)


def _share(df: pd.DataFrame, total: int) -> pd.Series:
    return df["requests"] / total if total else df["requests"] * 0.0


def _is_control_row(row) -> bool:
    return row["A1"] == "control" and row["A2"] == "control"


def _build_overall(prod: pd.DataFrame, sim: pd.DataFrame) -> pd.DataFrame:
    """Single-row overall comparison, plus a control-share row."""
    p = _aggregate(prod, []).iloc[0]
    s = _aggregate(sim, []).iloc[0]
    p_ctrl = prod[(prod["A1"] == "control") & (prod["A2"] == "control")]["requests"].sum()
    s_ctrl = sim[(sim["A1"] == "control") & (sim["A2"] == "control")]["requests"].sum()
    rows = [
        {"metric": "total_requests", "prod": int(p["requests"]), "sim": int(s["requests"]),
         "delta": int(s["requests"] - p["requests"]), "pass": True},
        {"metric": "total_orders", "prod": int(p["orders"]), "sim": int(s["orders"]),
         "delta": int(s["orders"] - p["orders"]), "pass": True},
        {"metric": "total_prepaid_orders", "prod": int(p["prepaid_orders"]),
         "sim": int(s["prepaid_orders"]),
         "delta": int(s["prepaid_orders"] - p["prepaid_orders"]), "pass": True},
        {"metric": "aggregate_CR", "prod": round(p["CR"], 4), "sim": round(s["CR"], 4),
         "delta": round(s["CR"] - p["CR"], 4),
         "pass": abs(s["CR"] - p["CR"]) <= CR_TOL},
        {"metric": "aggregate_Prepaid_rate", "prod": round(p["Prepaid"], 4),
         "sim": round(s["Prepaid"], 4),
         "delta": round(s["Prepaid"] - p["Prepaid"], 4),
         "pass": abs(s["Prepaid"] - p["Prepaid"]) <= PREPAID_TOL},
        {"metric": "control_traffic_share",
         "prod": round(p_ctrl / max(int(p["requests"]), 1), 4),
         "sim": round(s_ctrl / max(int(s["requests"]), 1), 4),
         "delta": round(s_ctrl / max(int(s["requests"]), 1) - p_ctrl / max(int(p["requests"]), 1), 4),
         "pass": abs(s_ctrl / max(int(s["requests"]), 1) - p_ctrl / max(int(p["requests"]), 1)) <= SHARE_TOL},
    ]
    return pd.DataFrame(rows)


def _build_per_arm(prod: pd.DataFrame, sim: pd.DataFrame) -> pd.DataFrame:
    """Per (A1, A2) — 5 rows. CR, Prepaid rate, traffic share with PASS/FAIL."""
    p = _aggregate(prod, ["A1", "A2"])
    s = _aggregate(sim, ["A1", "A2"])
    p_total = prod["requests"].sum()
    s_total = sim["requests"].sum()
    p["share"] = _share(p, p_total)
    s["share"] = _share(s, s_total)
    merged = p.merge(s, on=["A1", "A2"], how="outer", suffixes=("_prod", "_sim")).fillna(0.0)
    merged["share_delta"] = merged["share_sim"] - merged["share_prod"]
    merged["CR_delta"] = merged["CR_sim"] - merged["CR_prod"]
    merged["Prepaid_delta"] = merged["Prepaid_sim"] - merged["Prepaid_prod"]
    merged["pass"] = (
        (merged["share_delta"].abs() <= SHARE_TOL)
        & (merged["CR_delta"].abs() <= CR_TOL)
        & (merged["Prepaid_delta"].abs() <= PREPAID_TOL)
    )
    cols = [
        "A1", "A2",
        "requests_prod", "requests_sim",
        "share_prod", "share_sim", "share_delta",
        "CR_prod", "CR_sim", "CR_delta",
        "Prepaid_prod", "Prepaid_sim", "Prepaid_delta",
        "pass",
    ]
    out = merged[cols].copy()
    for c in ["share_prod", "share_sim", "share_delta",
              "CR_prod", "CR_sim", "CR_delta",
              "Prepaid_prod", "Prepaid_sim", "Prepaid_delta"]:
        out[c] = out[c].round(4)
    return out.sort_values(["A1", "A2"]).reset_index(drop=True)


def _build_per_cell(prod: pd.DataFrame, sim: pd.DataFrame) -> pd.DataFrame:
    p = _aggregate(prod, ["S1", "S2", "S3"])
    s = _aggregate(sim, ["S1", "S2", "S3"])
    p_total = prod["requests"].sum()
    s_total = sim["requests"].sum()
    p["share"] = _share(p, p_total)
    s["share"] = _share(s, s_total)
    merged = p.merge(
        s, on=["S1", "S2", "S3"], how="outer", suffixes=("_prod", "_sim")
    ).fillna(0.0)
    merged["share_delta"] = merged["share_sim"] - merged["share_prod"]
    merged["CR_delta"] = merged["CR_sim"] - merged["CR_prod"]
    merged["pass"] = (
        (merged["share_delta"].abs() <= SHARE_TOL)
        & (merged["CR_delta"].abs() <= CR_TOL)
    )
    cols = [
        "S1", "S2", "S3",
        "requests_prod", "requests_sim",
        "share_prod", "share_sim", "share_delta",
        "CR_prod", "CR_sim", "CR_delta",
        "pass",
    ]
    out = merged[cols].copy()
    for c in ["share_prod", "share_sim", "share_delta",
              "CR_prod", "CR_sim", "CR_delta"]:
        out[c] = out[c].round(4)
    return out.sort_values("requests_prod", ascending=False).reset_index(drop=True)


CONVERGED_TREATMENT_PP = 0.79   # winner picked: that treatment gets ~0.8 share
CONVERGED_CONTROL_PP = 0.99     # control-only: control gets 1.0 share


def _summarize_cell_decisions(cell_df: pd.DataFrame) -> dict:
    """For one cell's day-on-day rows, derive: first elimination day,
    convergence day, terminal state ('treatment_winner' / 'control_only'),
    and the winning arm (None if never converged in the window).
    """
    if cell_df.empty:
        return {"first_elim_day": None, "converged_day": None,
                "state": None, "winner": None}

    days = sorted(cell_df["date"].unique())
    day_idx = {d: i + 1 for i, d in enumerate(days)}

    first_elim_day = None
    converged_day = None
    state = None
    winner = None

    for d in days:
        day_df = cell_df[cell_df["date"] == d]
        arm_pp = {(r["A1"], r["A2"]): r["population_perc"] for _, r in day_df.iterrows()}
        non_control = {
            k: v for k, v in arm_pp.items()
            if not (k[0] == "control" and k[1] == "control")
        }
        control_pp = arm_pp.get(("control", "control"), 0.0)

        if first_elim_day is None and any(v == 0.0 for v in non_control.values()):
            first_elim_day = day_idx[d]

        if converged_day is None:
            if control_pp >= CONVERGED_CONTROL_PP:
                converged_day = day_idx[d]
                state = "control_only"
                winner = ("control", "control")
            else:
                winners = [k for k, v in non_control.items() if v >= CONVERGED_TREATMENT_PP]
                if winners:
                    converged_day = day_idx[d]
                    state = "treatment_winner"
                    winner = winners[0]

    return {
        "first_elim_day": first_elim_day,
        "converged_day": converged_day,
        "state": state,
        "winner": winner,
    }


def _build_decision_parity(prod: pd.DataFrame, sim: pd.DataFrame) -> pd.DataFrame:
    """Per-cell side-by-side V1 decision timeline (prod vs sim).

    For each of the 27 cells: when did V1 first eliminate an arm? When did the
    cell converge? To control or to a treatment? Which treatment? Are the
    decisions consistent between prod and sim? This is the test that matters
    for convergence research — aggregate fidelity is necessary but not
    sufficient.
    """
    cells = sorted(
        {tuple(r) for r in prod[["S1", "S2", "S3"]].drop_duplicates().to_numpy()}
        | {tuple(r) for r in sim[["S1", "S2", "S3"]].drop_duplicates().to_numpy()}
    )
    rows = []
    for s1, s2, s3 in cells:
        prod_cell = prod[(prod["S1"] == s1) & (prod["S2"] == s2) & (prod["S3"] == s3)]
        sim_cell = sim[(sim["S1"] == s1) & (sim["S2"] == s2) & (sim["S3"] == s3)]
        p = _summarize_cell_decisions(prod_cell)
        s = _summarize_cell_decisions(sim_cell)
        rows.append({
            "S1": s1, "S2": s2, "S3": s3,
            "prod_first_elim": p["first_elim_day"],
            "sim_first_elim":  s["first_elim_day"],
            "prod_converged":  p["converged_day"],
            "sim_converged":   s["converged_day"],
            "prod_state": p["state"] or "in_progress",
            "sim_state":  s["state"] or "in_progress",
            "prod_winner": f"{p['winner'][0]},{p['winner'][1]}" if p["winner"] else "(none)",
            "sim_winner":  f"{s['winner'][0]},{s['winner'][1]}" if s["winner"] else "(none)",
            "state_match": (p["state"] or "in_progress") == (s["state"] or "in_progress"),
            "winner_match": p["winner"] == s["winner"],
        })
    return pd.DataFrame(rows).sort_values(["S1", "S2", "S3"]).reset_index(drop=True)


def _build_per_cell_arm_summary(prod: pd.DataFrame, sim: pd.DataFrame) -> pd.DataFrame:
    """135-row joint detail compressed to a few summary stats."""
    p = _aggregate(prod, ["S1", "S2", "S3", "A1", "A2"])
    s = _aggregate(sim, ["S1", "S2", "S3", "A1", "A2"])
    merged = p.merge(
        s, on=["S1", "S2", "S3", "A1", "A2"], how="outer", suffixes=("_prod", "_sim")
    ).fillna(0.0)
    merged["CR_delta"] = (merged["CR_sim"] - merged["CR_prod"]).abs()
    rows = [
        {"metric": "n_pairs", "value": len(merged)},
        {"metric": "mean_abs_CR_delta", "value": round(merged["CR_delta"].mean(), 4)},
        {"metric": "median_abs_CR_delta", "value": round(merged["CR_delta"].median(), 4)},
        {"metric": "max_abs_CR_delta", "value": round(merged["CR_delta"].max(), 4)},
        {"metric": "pairs_within_2pp",
         "value": int((merged["CR_delta"] <= CR_TOL).sum())},
        {"metric": "pairs_within_5pp",
         "value": int((merged["CR_delta"] <= 0.05).sum())},
    ]
    return pd.DataFrame(rows)


def _df_to_md(title: str, df: pd.DataFrame) -> str:
    return f"### {title}\n\n{df.to_markdown(index=False)}\n\n"


def _write_combined_csv(path: Path, tables) -> None:
    """All four tables stacked into one long-form CSV with a 'table' column."""
    chunks = []
    for name, df in tables:
        d = df.copy()
        d.insert(0, "table", name)
        chunks.append(d)
    pd.concat(chunks, ignore_index=True).to_csv(path, index=False)


def _resolve_run_dir(run_dir: Optional[Path], runs_root: Path) -> Path:
    if run_dir is not None:
        return run_dir
    runs = sorted(runs_root.glob("*"))
    if not runs:
        raise SystemExit(f"no runs found under {runs_root}/. Run scripts/run_baseline.py first.")
    return runs[-1]


def compare_run_to_prod(
    run_dir: Path,
    prod_csv: Path,
    experiment_end_date: date,
):
    """Run the comparison and write `comparison_to_prod.csv` and `.md` into the run dir.

    Returns the four DataFrames (overall, per_arm, per_cell, per_cell_arm_summary)
    so callers can inspect or print them inline.
    """
    sim_csv = run_dir / "day_on_day.csv"
    if not sim_csv.exists():
        raise FileNotFoundError(f"missing {sim_csv}")
    prod = _load_prod(prod_csv, experiment_end_date)
    sim = _load_sim(sim_csv, experiment_end_date)

    overall = _build_overall(prod, sim)
    per_arm = _build_per_arm(prod, sim)
    per_cell = _build_per_cell(prod, sim)
    per_pair_summary = _build_per_cell_arm_summary(prod, sim)
    decision_parity = _build_decision_parity(prod, sim)

    tables = [
        ("overall", overall),
        ("per_arm", per_arm),
        ("per_cell", per_cell),
        ("per_cell_arm_summary", per_pair_summary),
        ("decision_parity", decision_parity),
    ]
    _write_combined_csv(run_dir / "comparison_to_prod.csv", tables)

    md = (
        f"# Comparison: simulator run vs prod day-on-day\n\n"
        f"- Run dir: `{run_dir}`\n"
        f"- Sim file: `{sim_csv.name}`\n"
        f"- Prod file: `{prod_csv.name}` (filtered to date ≤ {experiment_end_date})\n"
        f"- Sim filtered to the same window (date ≤ {experiment_end_date}) — apples-to-apples\n"
        f"- Tolerances: CR ±{CR_TOL*100:.0f}pp, Prepaid ±{PREPAID_TOL*100:.0f}pp, "
        f"share ±{SHARE_TOL*100:.0f}pp\n\n"
    )
    for name, df in tables:
        md += _df_to_md(name, df)
    (run_dir / "comparison_to_prod.md").write_text(md)
    return overall, per_arm, per_cell, per_pair_summary, decision_parity


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True,
                        help="Merchant folder under data/. Resolves prod csv + experiment_end + runs dir.")
    parser.add_argument("--run-dir", type=Path, default=None,
                        help="Defaults to the most recent runs/<merchant_lower>/* directory.")
    parser.add_argument("--prod-csv", type=Path, default=None,
                        help="Override the prod csv path. Defaults to data/<merchant>/experiment.csv.")
    parser.add_argument("--experiment-end", type=str, default=None,
                        help="Override the date cutoff. Defaults to merchant's config.experiment_end_date.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)
    prod_csv = args.prod_csv if args.prod_csv is not None else cfg.experiment_csv
    end_date = (
        datetime.strptime(args.experiment_end, "%Y-%m-%d").date()
        if args.experiment_end is not None else cfg.experiment_end_date
    )

    run_dir = _resolve_run_dir(args.run_dir, cfg.runs_dir)
    overall, per_arm, per_cell, per_pair_summary, decision_parity = compare_run_to_prod(
        run_dir, prod_csv=prod_csv, experiment_end_date=end_date,
    )

    print(f"wrote {run_dir / 'comparison_to_prod.csv'}")
    print(f"wrote {run_dir / 'comparison_to_prod.md'}")
    print()
    print("=== overall ===")
    print(overall.to_string(index=False))
    print()
    print("=== per_arm ===")
    print(per_arm.to_string(index=False))
    print()
    print("=== per_cell_arm_summary ===")
    print(per_pair_summary.to_string(index=False))
    print()
    n_pass = int(per_arm["pass"].sum() + per_cell["pass"].sum() + overall["pass"].sum())
    n_total = len(per_arm) + len(per_cell) + len(overall)
    print(f"overall + per_arm + per_cell PASS: {n_pass}/{n_total}")


if __name__ == "__main__":
    main()
