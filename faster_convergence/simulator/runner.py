"""Glue: load prod SPG -> run V1 with simulator-driven daily metrics."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

# V1 import — see project convention in CLAUDE.md
sys.path.insert(0, str((Path(__file__).resolve().parents[2] / "MAB_prod")))
from mab_production_code_redesigned import MABOptimizer  # type: ignore

from shared.archetype_schema import Archetype
from archetype_lab.generator import SimulatorGenerator
from .rules.base import ConvergenceRule


# Prod SPG signal labels (high/low + Risk variants) → archetype canonical labels (H/L/M).
# Hard-coded for TMC; future merchants register their own here when added.
_SIGNAL_LABEL_MAP = {
    "high": "H",
    "low": "L",
    "medium": "M",
    "High Risk": "H",
    "Medium Risk": "M",
    "Low Risk": "L",
}


def _normalize_label(v: str) -> str:
    return _SIGNAL_LABEL_MAP.get(v, v)


def _parse_pct(s) -> float:
    """'25.62%' -> 0.2562; numeric pass-through; NaN/'-' -> 0.0."""
    if pd.isna(s):
        return 0.0
    txt = str(s).strip().rstrip("%")
    try:
        v = float(txt)
    except ValueError:
        return 0.0
    return v / 100.0 if "%" in str(s) else v


def load_prod_spg_grid(
    spg_path: Path,
    control_population_percentage: float = 0.2,
) -> pd.DataFrame:
    """Read the prod SPG csv and produce a 27-cells × 5-arms DataFrame V1 can consume.

    Steps:
      1. Read with utf-8-sig to strip any BOM.
      2. Parse signals_json/actions_json (single-quoted dict literals → JSON).
      3. Normalize signal labels via _SIGNAL_LABEL_MAP so they match the archetype.
      4. Treat the 'SP' column as per-arm CR (it is, in this file — values like 25.62%).
      5. Set treatment population_percentage uniformly within each cell so the four
         treatment arms share (1 - control_population_percentage). The MAB will
         redistribute these as it converges.
      6. Append a control row per cell with A1=A2='control', SP='-',
         population_percentage=control_population_percentage.
    """
    raw = pd.read_csv(spg_path, encoding="utf-8-sig")

    def _to_jsonable(s: str) -> str:
        return s.replace("'", '"')

    sig = raw["signals_json"].map(lambda s: json.loads(_to_jsonable(s)))
    act = raw["actions_json"].map(lambda s: json.loads(_to_jsonable(s)))

    rows = pd.DataFrame({
        "S1": sig.map(lambda d: _normalize_label(d["S1"])),
        "S2": sig.map(lambda d: _normalize_label(d["S2"])),
        "S3": sig.map(lambda d: _normalize_label(d["S3"])),
        "A1": act.map(lambda d: int(d["A1"])),
        "A2": act.map(lambda d: int(d["A2"])),
        "conversion_rate": raw["SP"].map(_parse_pct),  # 'SP' col is per-arm CR
        "prepaid": 0.0,
        "requests": 0,
        "orders": 0,
        "prepaid_orders": 0,
        "flag_meanings": raw.get("flag_meanings", pd.Series([None] * len(raw))),
    })

    # Treatment SP (raw signal weight) — set to 1.0 per arm so V1 reads uniform.
    rows["SP"] = 1.0
    treatment_share = 1.0 - control_population_percentage
    n_treatment_per_cell = rows.groupby(["S1", "S2", "S3"]).size()
    if (n_treatment_per_cell != 4).any():
        bad = n_treatment_per_cell[n_treatment_per_cell != 4]
        raise ValueError(f"Expected 4 treatment arms per cell in SPG; found uneven cells: {bad.to_dict()}")
    rows["population_percentage"] = treatment_share / 4.0

    cells = rows[["S1", "S2", "S3"]].drop_duplicates().reset_index(drop=True)
    flag_meanings_value = (
        rows["flag_meanings"].dropna().iloc[0]
        if rows["flag_meanings"].notna().any()
        else None
    )
    control_rows = pd.DataFrame({
        "S1": cells["S1"],
        "S2": cells["S2"],
        "S3": cells["S3"],
        "A1": "control",
        "A2": "control",
        "conversion_rate": 0.0,
        "prepaid": 0.0,
        "requests": 0,
        "orders": 0,
        "prepaid_orders": 0,
        "flag_meanings": flag_meanings_value,
        "SP": "-",
        "population_percentage": control_population_percentage,
    })

    return pd.concat([rows, control_rows], ignore_index=True)


def _refresh_sp_alias(state: Dict[str, Any]) -> None:
    """Mirror V1's `SP` column into a numeric `sp` alias the static-sp test reads.
    Coerces the control row's `'-'` sentinel to its `population_percentage` so the
    column is uniformly numeric.
    """
    grid = state["grid"]
    sp_numeric = pd.to_numeric(grid["SP"], errors="coerce")
    grid["sp"] = sp_numeric.fillna(grid["population_percentage"]).astype(float)


def run_simulation(
    archetype: Archetype,
    max_days: Optional[int] = None,
    seed: int = 42,
    spg_path: Path = None,
    optimizing_threshold: float = 0.01,    # prod TMC = 1pp
    sufficing_threshold: float = 0.015,    # prod TMC = 1.5pp
    control_population_percentage: float = 0.2,
    min_orders_for_convergence: int = 200,
    optimizing_metric: str = "conversion_rate",
    sufficing_metric: str = "prepaid",
    rule: Optional[ConvergenceRule] = None,
    safety_cap_days: int = 2000,
    eval_horizon: Optional[int] = None,
) -> Dict[str, Any]:
    """Run the simulator + V1 until V1 reports status='completed', returning final state + audit.

    `max_days=None` (default) means run to natural completion — the loop only exits
    when every signal cell has converged or been force-terminated. `safety_cap_days`
    (default 2000) is the hard ceiling protecting against runaway: if the experiment
    has not completed by then, the loop exits with status='in_progress'. Pass an
    explicit `max_days=N` to cap shorter (e.g., for tests).

    `spg_path` is the per-merchant Day-1 SPG csv. flag_meanings is read from
    `archetype.flag_meanings` so the merchant's labels propagate into V1 state.

    `rule`, when provided, is applied AFTER V1.update_arm each day. It can
    force-terminate cells that V1 has not yet decided. If the rule terminates
    enough cells to flip `state['status']` to 'completed', the loop exits the
    same way a natural V1 convergence would.
    """
    if spg_path is None:
        raise TypeError("run_simulation requires spg_path (the merchant's SPG csv)")
    effective_cap = int(max_days) if max_days is not None else int(safety_cap_days)
    rng = np.random.default_rng(seed)
    spg = load_prod_spg_grid(Path(spg_path), control_population_percentage)

    state = MABOptimizer.initialise_mab_state(
        signal_inputs={"S1": "S1", "S2": "S2", "S3": "S3"},
        action_inputs={"A1": "A1", "A2": "A2"},
        signal_names=["S1", "S2", "S3"],
        action_names=["A1", "A2"],
        flag_meanings=dict(archetype.flag_meanings),
        optimizing_metric=optimizing_metric,
        sufficing_metric=sufficing_metric,
        network_spg_df=spg,
        control_population_percentage=control_population_percentage,
        min_orders_for_convergence=min_orders_for_convergence,
    )

    _refresh_sp_alias(state)

    gen = SimulatorGenerator(archetype=archetype, rng=rng)
    audit: List[Dict[str, Any]] = []
    metrics_history: List[pd.DataFrame] = []
    status = "in_progress"
    days_run = 0
    termination_day: Optional[int] = None  # first day V1 status flipped to 'completed'
    day1_sp = state["grid"]["sp"].to_numpy().copy()

    for d in range(1, effective_cap + 1):
        # Snapshot SP and population_percentage as they stood when this day's traffic
        # was allocated, BEFORE V1's update_arm mutates them. This is what an external
        # day-on-day report would record for the day.
        grid_snapshot = state["grid"][
            ["S1", "S2", "S3", "A1", "A2", "SP", "population_percentage"]
        ].copy()
        grid_snapshot["A1"] = grid_snapshot["A1"].astype(object)
        grid_snapshot["A2"] = grid_snapshot["A2"].astype(object)

        metrics_df, vols = gen.step(state)

        rule_actions: List[Dict[str, Any]] = []
        if not metrics_df.empty:
            day_metrics = metrics_df.copy()
            day_metrics["A1"] = day_metrics["A1"].astype(object)
            day_metrics["A2"] = day_metrics["A2"].astype(object)
            day_metrics = day_metrics.merge(
                grid_snapshot, on=["S1", "S2", "S3", "A1", "A2"], how="left"
            )
            day_metrics.insert(0, "day", d)
            metrics_history.append(day_metrics)

            state, results = MABOptimizer.update_arm(
                experiment_state=state,
                metrics_df=metrics_df,
                optimizing_threshold=optimizing_threshold,
                sufficing_threshold=sufficing_threshold,
            )
            _refresh_sp_alias(state)

            if rule is not None:
                rule_actions = rule.apply(state, d, archetype)
                if rule_actions:
                    _refresh_sp_alias(state)
        else:
            # Zero-traffic day: volume drew to 0 after clipping. Pass-through —
            # do not feed an empty DataFrame to V1.update_arm, which rejects schema-bare
            # frames. State and convergence carry over to the next day unchanged.
            results = {"status": state.get("status", "in_progress")}

        per_pair = (
            metrics_df.groupby(["S1", "S2", "S3", "A1", "A2"])["requests"].sum().to_dict()
            if not metrics_df.empty else {}
        )
        # Recompute convergence pct after rule actions (V1's results dict is pre-rule).
        n_total = len(state["grid"][state["signal_names"]].drop_duplicates())
        n_converged = len(state["converged_signals"])
        post_pct = (n_converged / n_total) * 100 if n_total > 0 else 0.0
        audit.append({
            "day": d,
            "total": vols["total"],
            "sig_pop": vols["sig_pop"],
            "eligible": vols["eligible"],
            "metrics_df_rows": len(metrics_df),
            "per_pair_requests": per_pair,
            "status": state.get("status", results.get("status", "in_progress")),
            "arms_converged_pct": post_pct,
            "rule_actions": rule_actions,
        })
        days_run = d
        status = state.get("status", results.get("status", "in_progress"))
        if status == "completed" and termination_day is None:
            termination_day = d
        # If eval_horizon is set, keep stepping past V1's `completed` so realized
        # post-termination behavior is captured for a fixed-horizon comparison.
        if status == "completed" and (eval_horizon is None or d >= eval_horizon):
            break

    return {
        "final_state": state,
        "audit_log": audit,
        "metrics_history": metrics_history,
        "days_run": days_run,
        "termination_day": termination_day,
        "status": status,
        "day1_sp": day1_sp,
    }


