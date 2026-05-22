"""Aggregate-window fidelity tests: simulated metrics over the full window
should track the merchant's observed aggregates within tolerance, and the
day-to-day variance signature (daily-CR std) should not be wildly off.

Skipped automatically for archetypes not fitted from historical data
(library-synthesized merchants, variants); their structural invariants
(static-sp, control share) still run but the fidelity bands don't apply.
"""
import numpy as np
import pandas as pd
import pytest

from archetype_lab.fitting import fit_archetype
# simulator.runner is still in simulator/ in Phase 2; moves to evaluation/runner in Phase 3.
from simulator.runner import run_simulation


@pytest.fixture(scope="module")
def sim_run(signals_csv, experiment_csv, spg_csv, tmc_flag_meanings):
    arch = fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)
    return arch, run_simulation(arch, max_days=15, seed=2026, spg_path=spg_csv)


def _is_historical(archetype) -> bool:
    return bool(archetype.provenance.get("fitted_from_history", False))


def _aggregate_grid(grid: pd.DataFrame) -> dict:
    cr = grid["orders"].sum() / max(1, grid["requests"].sum())
    prepaid = grid["prepaid_orders"].sum() / max(1, grid["orders"].sum())
    return {"cr": float(cr), "prepaid": float(prepaid), "requests": int(grid["requests"].sum())}


def test_aggregate_funnel_volumes(sim_run):
    """Σ simulated total/sig_pop/eligible over the run within ±10% of (mean × days)."""
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")

    log = result["audit_log"]
    days = len(log)
    sim_total = sum(d["total"] for d in log)
    sim_sig = sum(d["sig_pop"] for d in log)
    sim_elig = sum(d["eligible"] for d in log)

    exp_total = arch.daily_total_requests.mean * days
    exp_sig = exp_total * arch.daily_signal_population_rate.mean
    exp_elig = exp_sig * arch.daily_eligible_among_populated_rate.mean

    assert abs(sim_total - exp_total) / exp_total < 0.10
    assert abs(sim_sig - exp_sig) / exp_sig < 0.10
    # eligibility has the largest variance; allow more slack
    assert abs(sim_elig - exp_elig) / exp_elig < 0.20


def test_aggregate_cell_distribution_l1(sim_run):
    """L1 distance between simulated cell shares and joint_cell_pmf < 0.05."""
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")
    grid = result["final_state"]["grid"]
    by_cell = grid.groupby(["S1", "S2", "S3"])["requests"].sum()
    total = by_cell.sum()
    sim_pmf = (by_cell / total).to_dict()
    l1 = sum(abs(sim_pmf.get(cell, 0.0) - p) for cell, p in arch.joint_cell_pmf.items())
    assert l1 < 0.05, f"cell-distribution L1 distance {l1:.4f} exceeds 0.05"
    assert (by_cell > 0).sum() == 27


def test_aggregate_cr_within_2pp(sim_run):
    """Aggregate simulated CR within ±2pp of merchant's empirical aggregate CR."""
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")
    grid = result["final_state"]["grid"]
    sim_cr = grid["orders"].sum() / grid["requests"].sum()
    emp_cr = arch.provenance["empirical_aggregate_cr"]
    assert abs(sim_cr - emp_cr) < 0.02, (
        f"simulated aggregate CR {sim_cr:.4f} vs empirical {emp_cr:.4f}"
    )


def test_aggregate_prepaid_within_2pp(sim_run):
    """Aggregate simulated prepaid_rate within ±2pp of empirical aggregate."""
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")
    grid = result["final_state"]["grid"]
    if grid["orders"].sum() == 0:
        pytest.skip("no orders sampled in this run")
    sim_prepaid = grid["prepaid_orders"].sum() / grid["orders"].sum()
    emp_prepaid = arch.provenance["empirical_aggregate_prepaid_rate"]
    assert abs(sim_prepaid - emp_prepaid) < 0.02, (
        f"simulated aggregate prepaid {sim_prepaid:.4f} vs empirical {emp_prepaid:.4f}"
    )


def test_top_signal_action_pairs_within_3pp(sim_run):
    """Top-N populous (cell, action) aggregate CR within ±3pp of archetype truth."""
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")
    grid = result["final_state"]["grid"]
    by_pair = (
        grid.groupby(["S1", "S2", "S3", "A1", "A2"])
        .agg(requests=("requests", "sum"), orders=("orders", "sum"))
        .reset_index()
    )
    top = by_pair.sort_values("requests", ascending=False).head(10)
    failures = []
    for _, row in top.iterrows():
        cell = (row["S1"], row["S2"], row["S3"])
        action = (row["A1"], row["A2"])
        if row["requests"] < 100:
            continue  # small-sample noise dominates
        sim_cr = row["orders"] / row["requests"]
        truth = arch.signal_action_truth.get((cell, action))
        if truth is None:
            continue
        if abs(sim_cr - truth.cr) >= 0.03:
            failures.append((cell, action, sim_cr, truth.cr))
    assert not failures, (
        f"top pairs deviate >3pp from truth: {failures[:3]}"
    )


def test_variance_signature_daily_cr_std(sim_run):
    """Simulated daily-CR std must be in a reasonable bracket around empirical std.

    Catches the failure modes that matter for convergence work:
      - simulator emits ~constant CR (ratio < 0.3) — V1's convergence times
        would be misleadingly fast
      - simulator emits wildly inflated noise (ratio > 3.0) — V1 might never
        converge on data that should be easy
    A parametric Normal model naturally undershoots empirical variance because
    it doesn't capture day-of-week effects, promotions, or other unmodeled
    structure. We don't try to match exactly — only to bound both extremes.
    """
    arch, result = sim_run
    if not _is_historical(arch):
        pytest.skip("non-historical archetype; aggregate fidelity does not apply")
    emp_cr_series = arch.provenance.get("empirical_daily_cr") or []
    if len(emp_cr_series) < 3:
        pytest.skip("not enough empirical days to estimate variance")

    history = result["metrics_history"]
    daily_cr = []
    for day_df in history:
        req = day_df["requests"].sum()
        if req == 0:
            continue
        daily_cr.append(day_df["orders"].sum() / req)
    if len(daily_cr) < 3:
        pytest.skip("not enough simulated days")

    emp_std = float(np.std(emp_cr_series, ddof=1))
    sim_std = float(np.std(daily_cr, ddof=1))
    if emp_std < 0.005:
        pytest.skip("empirical std too small to bound ratio reliably")
    ratio = sim_std / emp_std
    assert 0.3 <= ratio <= 3.0, (
        f"daily-CR std ratio out of [0.3, 3.0]: simulated {sim_std:.4f} "
        f"vs empirical {emp_std:.4f} (ratio {ratio:.2f})"
    )


def test_control_arm_share_invariant(sim_run):
    """Two structural invariants for the control arm:
      1. In every cell that has not had any treatment-arm elimination, control's
         population_percentage stays at exactly 0.2 (V1 doesn't redistribute it away).
      2. In the early days (before V1 has had time to converge or eliminate anything),
         the day-aggregate control traffic share lands near 20%.
    Once V1 starts eliminating losing treatment arms, control's traffic share rises in
    those cells — that's correct prod behavior ("treatment didn't help, ship control"),
    so we don't assert a constant 20% across all days.
    """
    arch, result = sim_run
    grid = result["final_state"]["grid"]
    elim_arms = result["final_state"].get("eliminated_arms") or {}

    cells = {(s1, s2, s3) for s1, s2, s3 in grid[["S1", "S2", "S3"]].drop_duplicates().itertuples(index=False)}
    cells_no_elim = [c for c in cells if not elim_arms.get(c)]
    for cell in cells_no_elim:
        ctrl_row = grid[
            (grid["S1"] == cell[0]) & (grid["S2"] == cell[1]) & (grid["S3"] == cell[2])
            & (grid["A1"] == "control")
        ]
        assert len(ctrl_row) == 1
        assert abs(float(ctrl_row["population_percentage"].iloc[0]) - 0.2) < 1e-9

    early_shares = []
    for d in result["audit_log"][:3]:
        ppr = d["per_pair_requests"]
        total = sum(ppr.values())
        if total == 0:
            continue
        ctrl = sum(v for k, v in ppr.items() if k[3] == "control" and k[4] == "control")
        early_shares.append(ctrl / total)
    assert early_shares, "no early days had non-zero traffic"
    mean_early = float(np.mean(early_shares))
    assert abs(mean_early - 0.20) < 0.03, f"early control share {mean_early:.3f} ≉ 0.20"


def test_static_sp_invariant_and_redirect(sim_run):
    """sp is frozen; arms eliminated by V1 receive zero traffic on the final day."""
    arch, result = sim_run
    final_grid = result["final_state"]["grid"]
    day1_sp = result["day1_sp"]

    np.testing.assert_array_equal(final_grid["sp"].to_numpy(), day1_sp)

    elim_arms = result["final_state"].get("eliminated_arms") or {}
    if not elim_arms:
        pytest.skip("no arms eliminated in this run; redirect check vacuous")

    last_day_pairs = result["audit_log"][-1]["per_pair_requests"]
    for signal_tuple, arm_ids in elim_arms.items():
        for arm_id in arm_ids:
            if len(arm_id) != 2:
                continue
            a1, a2 = arm_id
            key = (signal_tuple[0], signal_tuple[1], signal_tuple[2], a1, a2)
            assert last_day_pairs.get(key, 0) == 0, (
                f"eliminated arm {key} still got traffic on final day"
            )
