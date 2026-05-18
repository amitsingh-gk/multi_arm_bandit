"""End-to-end smoke test: V1 must converge on a deliberately easy variant.

A variant with a clean +5pp CR gap between winner and all other arms is an
easy learning target. If V1 doesn't reach status='completed' within 60
simulated days here, the simulator-V1 pipeline is broken end-to-end and any
downstream "rule X converges in N days" claim is invalid.

The variant generator's normal output (a CR *swap* between arms — see
archetype_lab/variants.py) preserves real per-cell CR variance, which is
not what this test wants: we want a deliberately-clean gap. We therefore
construct the easy variant by calling make_variant for the provenance +
structure, then overwriting signal_action_truth directly with the synthetic
gap.
"""
from archetype_lab.fitting import fit_archetype
from archetype_lab.variants import make_variant
from shared.archetype_schema import SignalActionTruth
# simulator.runner is still in simulator/ in Phase 2; moves to evaluation/runner in Phase 3.
from simulator.runner import run_simulation


def test_v1_converges_on_easy_variant(signals_csv, experiment_csv, spg_csv, tmc_flag_meanings):
    """Smoke: V1 reaches status='completed' on a deliberately easy variant within 60 days.

    Three relaxations vs a real-merchant run, all justified for a pipeline
    smoke test (not a fidelity test):

      * Uniform joint_cell_pmf — TMC's real PMF is heavily skewed; the
        smallest cells get <0.1% of traffic and can never hit a min-orders
        threshold in any reasonable horizon. Overriding to uniform makes
        convergence achievable in every cell.
      * Synthetic +5pp gap between winner and all other arms in every cell —
        the real per-cell variance is noisy enough that V1's optimizing
        check eliminates close arms before the winner pulls ahead. A clean
        gap isolates the pipeline test from that noise.
      * sufficing_threshold=0 — prepaid is set identical across arms, so
        winner.prepaid − control.prepaid = 0. We're testing CR pickup, not
        joint discrimination.
      * min_orders_for_convergence=50 — at uniform PMF + TMC volume, 60 days
        gives ~720 orders per arm. 50 is well within reach and still ample
        evidence to detect a +5pp lift.

    If V1 can't reach status='completed' under these conditions, the simulator
    → V1 pipeline is broken end-to-end.
    """
    base = fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)
    winner = (1, 1)
    winner_per_cell = {cell: winner for cell in base.joint_cell_pmf.keys()}
    easy = make_variant(base, winner_per_cell)
    # Uniform cell distribution so every cell sees enough traffic to converge.
    easy.joint_cell_pmf = {cell: 1.0 / len(base.joint_cell_pmf) for cell in base.joint_cell_pmf}
    # Synthetic +5pp gap: winner=0.30, others=0.25, prepaid=0.99 uniform.
    forced: dict = {}
    for cell in easy.joint_cell_pmf:
        for action in easy.merchant_wide_action_truth:
            forced[(cell, action)] = SignalActionTruth(
                cr=0.30 if action == winner else 0.25,
                prepaid_rate=0.99,
                n_requests=0,
                historical_weight=0.0,
            )
    easy.signal_action_truth = forced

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
