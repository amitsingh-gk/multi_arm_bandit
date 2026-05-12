"""End-to-end smoke test: V1 must converge on a deliberately easy variant.

A variant where every cell has a clear +5pp winner is an easy learning target.
If V1 doesn't reach status='completed' within 60 simulated days here, the
simulator-V1 pipeline is broken end-to-end and any downstream "rule X
converges in N days" claim is invalid.
"""
import pytest

from simulator.fitting import fit_archetype
from simulator.runner import run_simulation
from simulator.variants import make_variant


def test_v1_converges_on_easy_variant(signals_csv, experiment_csv, spg_csv, tmc_flag_meanings):
    """Smoke: V1 reaches status='completed' on a deliberately easy variant within 60 days.

    Three relaxations vs a real-merchant run, all justified for a pipeline
    smoke test (not a fidelity test):

      * Uniform joint_cell_pmf — TMC's real PMF is heavily skewed; the
        smallest cells get <0.1% of traffic and can never hit a min-orders
        threshold in any reasonable horizon. Overriding to uniform makes
        convergence achievable in every cell.
      * sufficing_threshold=0 — make_variant lifts CR but not prepaid_rate,
        so winner.prepaid − control.prepaid ≈ 0. We're testing CR pickup,
        not joint discrimination.
      * min_orders_for_convergence=50 — at uniform PMF + TMC volume, 60 days
        gives ~720 orders per arm. 50 is well within reach and still ample
        evidence to detect a +5pp lift.

    If V1 can't reach status='completed' under these conditions, the simulator
    → V1 pipeline is broken end-to-end.
    """
    base = fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)
    winner = (1, 1)
    winner_per_cell = {cell: winner for cell in base.joint_cell_pmf.keys()}
    easy = make_variant(base, winner_per_cell, lift_pp=0.05)
    # Uniform cell distribution so every cell sees enough traffic to converge.
    easy.joint_cell_pmf = {cell: 1.0 / len(base.joint_cell_pmf) for cell in base.joint_cell_pmf}

    result = run_simulation(
        easy, max_days=60, seed=2026,
        spg_path=spg_csv,
        sufficing_threshold=0.0,
        min_orders_for_convergence=50,
    )
    assert result["status"] == "completed", (
        f"V1 didn't converge on the easy variant in 60 days "
        f"(reached day {result['days_run']}). Pipeline likely broken."
    )
