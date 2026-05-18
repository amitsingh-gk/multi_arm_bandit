"""Smoke tests for the Phase 2 convergence rules.

Build a tiny synthetic state directly (no full simulator pipeline) and exercise
each rule's apply() in isolation. End-to-end fidelity is covered by the actual
variant runs in Phase C/D/E.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import pytest

from shared.archetype_schema import (
    Archetype,
    NormalParams,
    ActionTruth,
    SignalActionTruth,
)
from simulator.rules import (
    HardStop,
    LongTailProjection,
    TrafficConvergenceStop,
)
from simulator.rules.base import (
    cumulative_orders_for_cell,
    evaluate_v1_decision,
    force_terminate_cell,
)


# --- Builders ----------------------------------------------------------------


SIGNAL_NAMES = ["S1", "S2", "S3"]
ACTION_NAMES = ["A1", "A2"]


def _build_grid(cells_to_arms: Dict[Tuple[str, str, str], Dict[Tuple[Any, Any], Dict[str, float]]]) -> pd.DataFrame:
    """Build a V1-shape grid DataFrame.

    cells_to_arms[(s1, s2, s3)][(a1, a2)] = {orders, conversion_rate, prepaid, population_percentage}
    Use ('control', 'control') for the control row; ints for treatments.
    """
    rows: List[Dict[str, Any]] = []
    for sig, arms in cells_to_arms.items():
        for arm, m in arms.items():
            rows.append({
                "S1": sig[0], "S2": sig[1], "S3": sig[2],
                "A1": arm[0], "A2": arm[1],
                "orders": m.get("orders", 0),
                "conversion_rate": m.get("conversion_rate", 0.0),
                "prepaid": m.get("prepaid", 0.0),
                "population_percentage": m.get("population_percentage", 0.2),
                "SP": 1.0,
                "requests": m.get("requests", 0),
                "prepaid_orders": m.get("prepaid_orders", 0),
            })
    return pd.DataFrame(rows)


def _make_state(grid: pd.DataFrame) -> Dict[str, Any]:
    return {
        "grid": grid.copy(),
        "signal_names": SIGNAL_NAMES,
        "action_names": ACTION_NAMES,
        "control_population_percentage": 0.2,
        "converged_signals": set(),
        "best_arms": {},
        "eliminated_arms": {},
        "history": [],
        "status": "in_progress",
    }


def _stub_archetype(joint: Dict[Tuple[str, str, str], float]) -> Archetype:
    flag_meanings = {"S1": "x", "S2": "y", "S3": "z", "A1": "p", "A2": "q"}
    sig_marg = {
        "S1": {"L": 0.34, "M": 0.33, "H": 0.33},
        "S2": {"L": 0.34, "M": 0.33, "H": 0.33},
        "S3": {"L": 0.34, "M": 0.33, "H": 0.33},
    }
    sig_cr = {"S1": {"L": 0.1, "M": 0.1, "H": 0.1},
              "S2": {"L": 0.1, "M": 0.1, "H": 0.1},
              "S3": {"L": 0.1, "M": 0.1, "H": 0.1}}
    mw = {
        ("control", "control"): ActionTruth(0.10, 0.99),
        (0, 0): ActionTruth(0.10, 0.99),
        (0, 1): ActionTruth(0.10, 0.99),
        (1, 0): ActionTruth(0.10, 0.99),
        (1, 1): ActionTruth(0.10, 0.99),
    }
    sat: Dict[Tuple[Tuple[str, str, str], Tuple[Any, Any]], SignalActionTruth] = {}
    for cell in joint.keys():
        for arm in mw.keys():
            sat[(cell, arm)] = SignalActionTruth(
                cr=mw[arm].cr, prepaid_rate=mw[arm].prepaid_rate, n_requests=0, historical_weight=0.0,
            )
    return Archetype(
        merchant_id="stub",
        merchant_name="stub",
        flag_meanings=flag_meanings,
        daily_total_requests=NormalParams(1000, 100),
        daily_signal_population_rate=NormalParams(0.5, 0.05),
        daily_eligible_among_populated_rate=NormalParams(0.5, 0.05),
        joint_cell_pmf=joint,
        signal_marginal_pmf=sig_marg,
        signal_cr_marginal=sig_cr,
        signal_action_truth=sat,
        merchant_wide_action_truth=mw,
        provenance={"fitted_from_history": False},
    )


# --- HardStop ----------------------------------------------------------------


def test_hard_stop_no_op_before_stop_day():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 50}, (0, 1): {"orders": 50},
            (1, 0): {"orders": 50}, (1, 1): {"orders": 50},
            ("control", "control"): {"orders": 50, "population_percentage": 0.2},
        },
    })
    state = _make_state(grid)
    arch = _stub_archetype({("L", "L", "L"): 1.0})

    audit = HardStop(stop_day=30).apply(state, day=29, archetype=arch)

    assert audit == []
    assert state["converged_signals"] == set()


def test_hard_stop_force_terminates_at_stop_day():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 50, "conversion_rate": 0.10},
            (0, 1): {"orders": 50, "conversion_rate": 0.13, "prepaid": 0.99},
            (1, 0): {"orders": 50, "conversion_rate": 0.10},
            (1, 1): {"orders": 50, "conversion_rate": 0.10},
            ("control", "control"): {"orders": 50, "conversion_rate": 0.10, "prepaid": 0.97, "population_percentage": 0.2},
        },
        ("M", "M", "M"): {
            (0, 0): {"orders": 50, "conversion_rate": 0.10},
            (0, 1): {"orders": 50, "conversion_rate": 0.10},
            (1, 0): {"orders": 50, "conversion_rate": 0.10},
            (1, 1): {"orders": 50, "conversion_rate": 0.10},
            ("control", "control"): {"orders": 50, "conversion_rate": 0.10, "population_percentage": 0.2},
        },
    })
    state = _make_state(grid)
    arch = _stub_archetype({("L", "L", "L"): 0.5, ("M", "M", "M"): 0.5})

    audit = HardStop(stop_day=30).apply(state, day=30, archetype=arch)

    assert len(audit) == 2
    assert state["converged_signals"] == {("L", "L", "L"), ("M", "M", "M")}
    # (L,L,L): treatment (0,1) beats control on both metrics → ships (0,1)
    assert state["best_arms"][("L", "L", "L")] == {"A1": 0, "A2": 1}
    # (M,M,M): nothing beats control → ships control
    assert state["best_arms"][("M", "M", "M")] == {"A1": "control", "A2": "control"}


def test_hard_stop_skips_already_converged():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 50, "conversion_rate": 0.10},
            (0, 1): {"orders": 50, "conversion_rate": 0.10},
            (1, 0): {"orders": 50, "conversion_rate": 0.10},
            (1, 1): {"orders": 50, "conversion_rate": 0.10},
            ("control", "control"): {"orders": 50, "conversion_rate": 0.10, "population_percentage": 0.2},
        },
    })
    state = _make_state(grid)
    state["converged_signals"].add(("L", "L", "L"))
    state["best_arms"][("L", "L", "L")] = {"A1": "control", "A2": "control"}
    arch = _stub_archetype({("L", "L", "L"): 1.0})

    audit = HardStop(stop_day=30).apply(state, day=30, archetype=arch)
    assert audit == []


# --- TrafficConvergenceStop --------------------------------------------------


def test_traffic_convergence_below_threshold_no_op():
    cells = [("L", "L", "L"), ("M", "M", "M"), ("H", "H", "H")]
    grid = _build_grid({c: {("control", "control"): {"orders": 10, "population_percentage": 0.2}} for c in cells})
    state = _make_state(grid)
    state["converged_signals"].add(("L", "L", "L"))  # 0.34 of traffic
    state["best_arms"][("L", "L", "L")] = {"A1": "control", "A2": "control"}
    arch = _stub_archetype({c: 1 / 3 for c in cells})

    audit = TrafficConvergenceStop(threshold=0.8).apply(state, day=10, archetype=arch)
    assert audit == []


def test_traffic_convergence_triggers_at_threshold():
    cells = [("L", "L", "L"), ("M", "M", "M"), ("H", "H", "H")]
    arms = {
        (0, 0): {"orders": 50, "conversion_rate": 0.10},
        (0, 1): {"orders": 50, "conversion_rate": 0.10},
        (1, 0): {"orders": 50, "conversion_rate": 0.10},
        (1, 1): {"orders": 50, "conversion_rate": 0.10},
        ("control", "control"): {"orders": 50, "conversion_rate": 0.10, "population_percentage": 0.2},
    }
    grid = _build_grid({c: arms for c in cells})
    state = _make_state(grid)
    state["converged_signals"].update({("L", "L", "L"), ("M", "M", "M")})
    state["best_arms"][("L", "L", "L")] = {"A1": "control", "A2": "control"}
    state["best_arms"][("M", "M", "M")] = {"A1": "control", "A2": "control"}
    # weights: H,H,H is the long-tail (10%), the others are 45% each → converged share = 90%
    arch = _stub_archetype({("L", "L", "L"): 0.45, ("M", "M", "M"): 0.45, ("H", "H", "H"): 0.10})

    rule = TrafficConvergenceStop(threshold=0.8)
    audit = rule.apply(state, day=15, archetype=arch)

    assert len(audit) == 1
    assert audit[0]["signal_group"] == ("H", "H", "H")
    assert state["converged_signals"] == set(cells)
    assert rule._triggered is True
    assert rule._trigger_day == 15


def test_traffic_convergence_no_double_trigger():
    cells = [("L", "L", "L"), ("M", "M", "M"), ("H", "H", "H")]
    arms = {("control", "control"): {"orders": 50, "population_percentage": 0.2}}
    grid = _build_grid({c: arms for c in cells})
    state = _make_state(grid)
    state["converged_signals"].update({("L", "L", "L"), ("M", "M", "M")})
    state["best_arms"][("L", "L", "L")] = {"A1": "control", "A2": "control"}
    state["best_arms"][("M", "M", "M")] = {"A1": "control", "A2": "control"}
    arch = _stub_archetype({("L", "L", "L"): 0.45, ("M", "M", "M"): 0.45, ("H", "H", "H"): 0.10})

    rule = TrafficConvergenceStop(threshold=0.8)
    rule.apply(state, day=15, archetype=arch)
    history_len_after_first = len(state["history"])
    rule.apply(state, day=16, archetype=arch)
    assert len(state["history"]) == history_len_after_first  # no new entries


# --- LongTailProjection ------------------------------------------------------


def test_long_tail_projection_no_donor_skips():
    grid = _build_grid({
        ("L", "L", "L"): {("control", "control"): {"orders": 1, "population_percentage": 0.2}},
    })
    state = _make_state(grid)
    arch = _stub_archetype({("L", "L", "L"): 1.0})

    audit = LongTailProjection().apply(state, day=10, archetype=arch)
    assert audit == []


def test_long_tail_projection_projects_via_signal_marginal_with_most_orders():
    """Once the top-N cells (by archetype.joint_cell_pmf) have converged, the rule
    fires and force-terminates each remaining cell using the signal-marginal with
    the highest aggregate orders among the converged set."""
    cells = [("L", "L", "L"), ("L", "L", "M"), ("M", "H", "H")]

    def cell_arms(orders_per_arm, treatment_cr, control_cr):
        return {
            (0, 0): {"orders": orders_per_arm, "requests": 1000, "conversion_rate": treatment_cr,
                     "prepaid": 0.95, "prepaid_orders": int(orders_per_arm * 0.95)},
            (0, 1): {"orders": orders_per_arm, "requests": 1000, "conversion_rate": treatment_cr,
                     "prepaid": 0.95, "prepaid_orders": int(orders_per_arm * 0.95)},
            (1, 0): {"orders": orders_per_arm, "requests": 1000, "conversion_rate": treatment_cr,
                     "prepaid": 0.95, "prepaid_orders": int(orders_per_arm * 0.95)},
            (1, 1): {"orders": int(orders_per_arm * 1.5), "requests": 1000, "conversion_rate": treatment_cr + 0.05,
                     "prepaid": 0.99, "prepaid_orders": int(orders_per_arm * 1.5 * 0.99)},
            ("control", "control"): {"orders": orders_per_arm, "requests": 1000, "conversion_rate": control_cr,
                                     "prepaid": 0.95, "prepaid_orders": int(orders_per_arm * 0.95),
                                     "population_percentage": 0.2},
        }

    grid = _build_grid({
        ("L", "L", "L"): cell_arms(500, treatment_cr=0.30, control_cr=0.10),
        ("L", "L", "M"): cell_arms(500, treatment_cr=0.30, control_cr=0.10),
        ("M", "H", "H"): cell_arms(0, treatment_cr=0.0, control_cr=0.0),
    })
    state = _make_state(grid)
    state["converged_signals"].update({("L", "L", "L"), ("L", "L", "M")})
    state["best_arms"][("L", "L", "L")] = {"A1": 1, "A2": 1}
    state["best_arms"][("L", "L", "M")] = {"A1": 1, "A2": 1}
    arch = _stub_archetype({("L", "L", "L"): 0.5, ("L", "L", "M"): 0.45, ("M", "H", "H"): 0.05})

    rule = LongTailProjection(top_n=2)
    audit = rule.apply(state, day=10, archetype=arch)

    assert len(audit) == 1
    assert audit[0]["signal_group"] == ("M", "H", "H")
    assert audit[0]["projected_winner"] == (1, 1)
    assert state["best_arms"][("M", "H", "H")] == {"A1": 1, "A2": 1}
    assert rule._fired is True


def test_long_tail_projection_fires_once():
    """A second apply() after the trigger has fired should be a no-op."""
    cells = [("L", "L", "L"), ("L", "L", "M"), ("M", "H", "H")]
    common_arms = {
        (0, 0): {"orders": 100, "requests": 500, "conversion_rate": 0.20, "prepaid": 0.99, "prepaid_orders": 99},
        (0, 1): {"orders": 100, "requests": 500, "conversion_rate": 0.20, "prepaid": 0.99, "prepaid_orders": 99},
        (1, 0): {"orders": 100, "requests": 500, "conversion_rate": 0.20, "prepaid": 0.99, "prepaid_orders": 99},
        (1, 1): {"orders": 150, "requests": 500, "conversion_rate": 0.30, "prepaid": 0.99, "prepaid_orders": 148},
        ("control", "control"): {"orders": 50, "requests": 500, "conversion_rate": 0.10, "prepaid": 0.99,
                                 "prepaid_orders": 49, "population_percentage": 0.2},
    }
    grid = _build_grid({c: common_arms for c in cells})
    state = _make_state(grid)
    state["converged_signals"].update({("L", "L", "L"), ("L", "L", "M")})
    state["best_arms"][("L", "L", "L")] = {"A1": 1, "A2": 1}
    state["best_arms"][("L", "L", "M")] = {"A1": 1, "A2": 1}
    arch = _stub_archetype({("L", "L", "L"): 0.5, ("L", "L", "M"): 0.45, ("M", "H", "H"): 0.05})

    rule = LongTailProjection(top_n=2)
    first = rule.apply(state, day=5, archetype=arch)
    history_after_first = len(state["history"])

    second = rule.apply(state, day=6, archetype=arch)

    assert len(first) == 1
    assert second == []
    assert len(state["history"]) == history_after_first


# --- force_terminate_cell direct ---------------------------------------------


def test_force_terminate_cell_writes_v1_convention_winner():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"population_percentage": 0.2},
            (0, 1): {"population_percentage": 0.2},
            (1, 0): {"population_percentage": 0.2},
            (1, 1): {"population_percentage": 0.2},
            ("control", "control"): {"population_percentage": 0.2},
        },
    })
    state = _make_state(grid)

    force_terminate_cell(state, ("L", "L", "L"), (1, 1), rule_name="test")

    g = state["grid"]
    cell_mask = (g["S1"] == "L") & (g["S2"] == "L") & (g["S3"] == "L")
    cell = g[cell_mask]
    assert ("L", "L", "L") in state["converged_signals"]
    assert state["best_arms"][("L", "L", "L")] == {"A1": 1, "A2": 1}
    # winner gets 0.8, control gets 0.2, others 0.0
    winner = cell[(cell["A1"] == 1) & (cell["A2"] == 1)]["population_percentage"].iloc[0]
    control = cell[(cell["A1"] == "control")]["population_percentage"].iloc[0]
    losers_total = cell[(cell["A1"] != "control") & ~((cell["A1"] == 1) & (cell["A2"] == 1))]["population_percentage"].sum()
    assert pytest.approx(winner) == 0.8
    assert pytest.approx(control) == 0.2
    assert pytest.approx(losers_total) == 0.0
    # eliminated set excludes winner; includes 3 losing treatment arms
    eliminated = state["eliminated_arms"][("L", "L", "L")]
    assert len(eliminated) == 3
    assert (1, 1) not in eliminated


def test_force_terminate_cell_writes_v1_convention_control():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"population_percentage": 0.2},
            (0, 1): {"population_percentage": 0.2},
            (1, 0): {"population_percentage": 0.2},
            (1, 1): {"population_percentage": 0.2},
            ("control", "control"): {"population_percentage": 0.2},
        },
    })
    state = _make_state(grid)

    force_terminate_cell(state, ("L", "L", "L"), "control", rule_name="test")

    g = state["grid"]
    cell = g[(g["S1"] == "L") & (g["S2"] == "L") & (g["S3"] == "L")]
    control_pp = cell[cell["A1"] == "control"]["population_percentage"].iloc[0]
    treatment_pp = cell[cell["A1"] != "control"]["population_percentage"].sum()
    assert pytest.approx(control_pp) == 1.0
    assert pytest.approx(treatment_pp) == 0.0
    assert state["best_arms"][("L", "L", "L")] == {"A1": "control", "A2": "control"}
    # All 4 treatment arms eliminated
    assert len(state["eliminated_arms"][("L", "L", "L")]) == 4


def test_evaluate_v1_decision_picks_best_treatment_when_both_thresholds_met():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
            (0, 1): {"orders": 200, "conversion_rate": 0.13, "prepaid": 0.99},  # winner
            (1, 0): {"orders": 200, "conversion_rate": 0.12, "prepaid": 0.99},
            (1, 1): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
            ("control", "control"): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
        },
    })
    cell_g = grid[(grid["S1"] == "L") & (grid["S2"] == "L") & (grid["S3"] == "L")]
    decision = evaluate_v1_decision(
        cell_g, action_names=ACTION_NAMES,
        optimizing_metric="conversion_rate", sufficing_metric="prepaid",
        optimizing_threshold=0.01, sufficing_threshold=0.015,
    )
    assert decision == (0, 1)


def test_evaluate_v1_decision_returns_control_when_no_treatment_meets_both():
    # Sufficing is a guardrail (treatment fails only if prepaid drops > sufficing_threshold below control).
    # To make (0,0) fail sufficing under guardrail, its prepaid must drop by more than 1.5pp (control=0.97 → must be < 0.955).
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 200, "conversion_rate": 0.13, "prepaid": 0.94},  # CR up but prepaid drops > 1.5pp → fails sufficing
            (0, 1): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.99},  # prepaid up but CR flat → fails optimizing
            (1, 0): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
            (1, 1): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
            ("control", "control"): {"orders": 200, "conversion_rate": 0.10, "prepaid": 0.97},
        },
    })
    cell_g = grid[(grid["S1"] == "L") & (grid["S2"] == "L") & (grid["S3"] == "L")]
    decision = evaluate_v1_decision(
        cell_g, action_names=ACTION_NAMES,
        optimizing_metric="conversion_rate", sufficing_metric="prepaid",
        optimizing_threshold=0.01, sufficing_threshold=0.015,
    )
    assert decision == "control"


def test_cumulative_orders_for_cell():
    grid = _build_grid({
        ("L", "L", "L"): {
            (0, 0): {"orders": 1},
            (0, 1): {"orders": 2},
            (1, 0): {"orders": 3},
            (1, 1): {"orders": 4},
            ("control", "control"): {"orders": 10},
        },
        ("M", "M", "M"): {("control", "control"): {"orders": 5}},
    })
    state = _make_state(grid)
    assert cumulative_orders_for_cell(state, ("L", "L", "L")) == 20
    assert cumulative_orders_for_cell(state, ("M", "M", "M")) == 5
