import numpy as np
import pandas as pd
import pytest
from shared.archetype_schema import Archetype
from archetype_lab.fitting import fit_archetype
from archetype_lab.generator import (
    sample_daily_volumes,
    sample_cell_counts,
    allocate_actions,
    sample_outcomes,
    extract_eliminated_and_best,
    SimulatorGenerator,
)


@pytest.fixture(scope="session")
def tmc_archetype(signals_csv, experiment_csv, tmc_flag_meanings) -> Archetype:
    return fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)


def test_sample_daily_volumes_shape(tmc_archetype):
    rng = np.random.default_rng(42)
    rec = sample_daily_volumes(tmc_archetype, rng)
    assert rec["total"] >= 0
    assert 0 <= rec["sig_pop"] <= rec["total"]
    assert 0 <= rec["eligible"] <= rec["sig_pop"]


def test_sample_daily_volumes_means_converge(tmc_archetype):
    """Over 5,000 sim days, mean total/sig_pop/eligible track NormalParams means within tolerance."""
    rng = np.random.default_rng(0)
    n = 5000
    totals, sigs, eligs = [], [], []
    for _ in range(n):
        r = sample_daily_volumes(tmc_archetype, rng)
        totals.append(r["total"]); sigs.append(r["sig_pop"]); eligs.append(r["eligible"])

    emp_total = tmc_archetype.daily_total_requests.mean
    emp_sig = emp_total * tmc_archetype.daily_signal_population_rate.mean
    emp_elig = emp_sig * tmc_archetype.daily_eligible_among_populated_rate.mean

    # Volume is clipped >= 0 so the empirical mean drifts up slightly when std is large
    # relative to mean; rates clipped to [0,1]. Generous tolerance accommodates that.
    assert abs(np.mean(totals) - emp_total) / emp_total < 0.05
    assert abs(np.mean(sigs) - emp_sig) / emp_sig < 0.10
    assert abs(np.mean(eligs) - emp_elig) / emp_elig < 0.20


def test_sample_cell_counts_sums_to_n(tmc_archetype):
    rng = np.random.default_rng(7)
    counts = sample_cell_counts(tmc_archetype, n_eligible=2000, rng=rng)
    assert sum(counts.values()) == 2000
    assert set(counts.keys()) == set(tmc_archetype.joint_cell_pmf.keys())


def test_sample_cell_counts_converges_to_pmf(tmc_archetype):
    rng = np.random.default_rng(7)
    n = 200_000
    counts = sample_cell_counts(tmc_archetype, n_eligible=n, rng=rng)
    for cell, p in tmc_archetype.joint_cell_pmf.items():
        emp_p = counts[cell] / n
        assert abs(emp_p - p) < 0.01, f"cell {cell}: emp={emp_p:.4f} vs {p:.4f}"


def _stub_grid_5_arms() -> pd.DataFrame:
    """Synthetic 27-cells × 5-arms grid (4 treatment + 1 control), uniform shares."""
    rows = []
    for s1 in ("L", "M", "H"):
        for s2 in ("L", "M", "H"):
            for s3 in ("L", "M", "H"):
                for a1 in (0, 1):
                    for a2 in (0, 1):
                        rows.append({
                            "S1": s1, "S2": s2, "S3": s3, "A1": a1, "A2": a2,
                            "population_percentage": 0.2,
                        })
                rows.append({
                    "S1": s1, "S2": s2, "S3": s3,
                    "A1": "control", "A2": "control",
                    "population_percentage": 0.2,
                })
    return pd.DataFrame(rows)


def test_allocate_actions_uniform_5_arms_no_eliminations():
    """No eliminations: each of 5 arms gets ~20% of cell traffic."""
    rng = np.random.default_rng(13)
    cell_counts = {("L", "L", "M"): 200_000}
    grid = _stub_grid_5_arms()
    pair_counts = allocate_actions(
        cell_counts, grid, eliminated=set(), best_arm={}, rng=rng,
    )
    for action in [(0, 0), (0, 1), (1, 0), (1, 1), ("control", "control")]:
        n = pair_counts[(("L", "L", "M"), action)]
        assert abs(n / 200_000 - 0.20) < 0.01, f"{action}: got {n}"


def test_allocate_actions_one_elimination_donates_to_best():
    """Eliminate (0,0); best=(1,1); (1,1) takes (0,0)'s 20% share."""
    rng = np.random.default_rng(13)
    cell_counts = {("L", "L", "M"): 200_000}
    grid = _stub_grid_5_arms()
    eliminated = {(("L", "L", "M"), (0, 0))}
    best_arm = {("L", "L", "M"): (1, 1)}
    pair_counts = allocate_actions(cell_counts, grid, eliminated, best_arm, rng)
    assert pair_counts[(("L", "L", "M"), (0, 0))] == 0
    assert abs(pair_counts[(("L", "L", "M"), (1, 1))] / 200_000 - 0.40) < 0.01
    assert abs(pair_counts[(("L", "L", "M"), ("control", "control"))] / 200_000 - 0.20) < 0.01


def test_extract_eliminated_and_best_preserves_control_token():
    """When V1 reports best='control', we keep it as a string — don't collapse to 0."""
    grid = _stub_grid_5_arms()
    state = {
        "grid": grid,
        "signal_names": ["S1", "S2", "S3"],
        "action_names": ["A1", "A2"],
        "eliminated_arms": {("L", "L", "M"): {(1, 0)}},
        "best_arms": {("L", "L", "M"): {"A1": "control", "A2": "control"}},
    }
    eliminated, best_arm = extract_eliminated_and_best(state)
    assert (("L", "L", "M"), (1, 0)) in eliminated
    assert best_arm[("L", "L", "M")] == ("control", "control")


def test_sample_outcomes_converges(tmc_archetype):
    rng = np.random.default_rng(99)
    cell, action = ("L", "L", "M"), (1, 0)
    n = 200_000
    out = sample_outcomes(tmc_archetype, {(cell, action): n}, rng)
    truth = tmc_archetype.signal_action_truth[(cell, action)]
    row = out[(cell, action)]
    assert abs(row["orders"] / n - truth.cr) < 0.005
    if row["orders"] > 0:
        assert abs(row["prepaid_orders"] / row["orders"] - truth.prepaid_rate) < 0.01


def test_sample_outcomes_zero_count_emits_zeros(tmc_archetype):
    rng = np.random.default_rng(99)
    out = sample_outcomes(tmc_archetype, {(("L", "L", "M"), (1, 0)): 0}, rng)
    row = out[(("L", "L", "M"), (1, 0))]
    assert row["requests"] == 0
    assert row["orders"] == 0
    assert row["prepaid_orders"] == 0


def test_sample_outcomes_supports_control_arm(tmc_archetype):
    rng = np.random.default_rng(99)
    cell, action = ("L", "L", "M"), ("control", "control")
    n = 100_000
    out = sample_outcomes(tmc_archetype, {(cell, action): n}, rng)
    truth = tmc_archetype.signal_action_truth[(cell, action)]
    row = out[(cell, action)]
    assert abs(row["orders"] / n - truth.cr) < 0.01


def test_generator_step_returns_metrics_df(tmc_archetype):
    rng = np.random.default_rng(2026)
    gen = SimulatorGenerator(archetype=tmc_archetype, rng=rng)
    grid = _stub_grid_5_arms()
    state = {"grid": grid, "best_arms": {}, "eliminated_arms": {}, "signal_names": ["S1","S2","S3"], "action_names": ["A1","A2"]}
    metrics_df, audit = gen.step(state)

    for col in ["S1", "S2", "S3", "A1", "A2", "requests", "orders", "prepaid_orders"]:
        assert col in metrics_df.columns
    assert "historical_weight" in metrics_df.columns
    assert len(metrics_df) <= 27 * 5  # at most 135 rows; cells with 0 may be omitted

    assert audit["total"] >= audit["sig_pop"] >= audit["eligible"]
    assert audit["eligible"] == metrics_df["requests"].sum()
