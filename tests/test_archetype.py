from shared.archetype_schema import (
    Archetype, SignalActionTruth, ActionTruth, NormalParams,
)
import json


_FLAG_MEANINGS = {
    "S1": "high_aov_perc_processed",
    "S2": "prepaid_perc_processed",
    "S3": "model_risk_flag",
    "A1": "show_method_pricing",
    "A2": "show_upi_preffered_panel",
}


def _make(**overrides):
    sat = SignalActionTruth(cr=0.14, prepaid_rate=1.0, n_requests=1639, historical_weight=0.97)
    base = dict(
        merchant_id=22,
        merchant_name="The Man Company",
        flag_meanings=_FLAG_MEANINGS,
        daily_total_requests=NormalParams(mean=7682.0, std=420.0),
        daily_signal_population_rate=NormalParams(mean=0.52, std=0.02),
        daily_eligible_among_populated_rate=NormalParams(mean=0.43, std=0.14),
        joint_cell_pmf={("L", "L", "M"): 0.293},
        signal_marginal_pmf={"high_aov_perc_processed": {"L": 0.7, "M": 0.2, "H": 0.1}},
        signal_cr_marginal={"high_aov_perc_processed": {"L": 0.27, "M": 0.22, "H": 0.18}},
        signal_action_truth={(("L", "L", "M"), (1, 0)): sat},
        merchant_wide_action_truth={(0, 0): ActionTruth(cr=0.255, prepaid_rate=0.993)},
        provenance={"fit_date": "2026-05-01"},
    )
    base.update(overrides)
    return Archetype(**base)


def test_archetype_holds_required_fields():
    a = _make()
    assert a.merchant_id == 22
    assert a.flag_meanings["S1"] == "high_aov_perc_processed"
    assert a.signal_marginal_pmf["high_aov_perc_processed"]["L"] == 0.7
    sat = a.signal_action_truth[(("L", "L", "M"), (1, 0))]
    assert sat.historical_weight == 0.97
    assert a.daily_total_requests.mean == 7682.0


def test_archetype_round_trip(tmp_path):
    a = _make()
    path = tmp_path / "tmc.json"
    a.to_json(path)
    b = Archetype.from_json(path)
    assert b.merchant_id == 22
    assert b.flag_meanings == a.flag_meanings
    assert b.signal_marginal_pmf == a.signal_marginal_pmf
    assert b.signal_cr_marginal == a.signal_cr_marginal
    assert b.joint_cell_pmf[("L", "L", "M")] == 0.293
    assert b.daily_total_requests == a.daily_total_requests
    assert b.daily_signal_population_rate == a.daily_signal_population_rate
    sat = b.signal_action_truth[(("L", "L", "M"), (1, 0))]
    assert sat.historical_weight == 0.97
    assert json.loads(path.read_text())["merchant_id"] == 22


def test_archetype_round_trip_preserves_control_arm():
    """('control','control') keys must survive JSON encode/decode without int-coercion."""
    sat_ctrl = SignalActionTruth(cr=0.24, prepaid_rate=1.0, n_requests=125, historical_weight=0.71)
    a = _make(
        signal_action_truth={
            (("L", "L", "M"), (1, 0)): SignalActionTruth(0.14, 1.0, 100, 0.66),
            (("L", "L", "M"), ("control", "control")): sat_ctrl,
        },
        merchant_wide_action_truth={
            (0, 0): ActionTruth(0.25, 0.99),
            ("control", "control"): ActionTruth(0.24, 0.99),
        },
    )
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "x.json"
        a.to_json(p)
        b = Archetype.from_json(p)
        assert (("L", "L", "M"), ("control", "control")) in b.signal_action_truth
        assert ("control", "control") in b.merchant_wide_action_truth


def test_fidelity_summary_reports_traffic_weighted_historical_share():
    """Two pairs: one well-observed (weight 0.9, 1000 requests), one sparse (weight 0.1, 50)."""
    a = _make(
        signal_action_truth={
            (("L", "L", "M"), (1, 0)): SignalActionTruth(0.14, 1.0, 1000, 0.9),
            (("L", "L", "M"), (0, 0)): SignalActionTruth(0.20, 1.0, 50, 0.1),
        },
    )
    s = a.fidelity_summary()
    assert s["n_signal_action_pairs"] == 2
    # Weighted: (0.9 * 1000 + 0.1 * 50) / 1050 ≈ 0.862
    assert abs(s["weighted_historical_fraction"] - (905 / 1050)) < 1e-9
    assert s["low_weight_pairs"] == 1
    # Low-weight share = 50 / 1050
    assert abs(s["low_weight_traffic_share"] - 50 / 1050) < 1e-9


def test_fidelity_summary_handles_zero_traffic():
    a = _make(
        signal_action_truth={
            (("L", "L", "M"), (1, 0)): SignalActionTruth(0.14, 1.0, 0, 0.0),
        },
    )
    s = a.fidelity_summary()
    assert s["n_signal_action_pairs"] == 1
    assert s["weighted_historical_fraction"] == 0.0
    assert s["low_weight_traffic_share"] == 0.0
