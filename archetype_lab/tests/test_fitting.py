import pandas as pd
from archetype_lab.fitting import (
    overlap_dates,
    fit_daily_totals,
    fit_funnel_rates,
    fit_joint_cell_pmf,
    fit_signal_action_truth,
    fit_merchant_wide_action_truth,
    fit_signal_marginals,
    fit_archetype,
)
from shared.archetype_schema import Archetype, NormalParams


def test_overlap_dates_intersects_both_sources(signals_csv, experiment_csv):
    dates = overlap_dates(signals_csv, experiment_csv)
    assert len(dates) >= 1
    assert dates == sorted(set(dates))


def test_fit_daily_totals_returns_normal_params(signals_csv, experiment_csv):
    dates = overlap_dates(signals_csv, experiment_csv)
    params = fit_daily_totals(signals_csv, dates)
    assert isinstance(params, NormalParams)
    assert params.mean > 0
    assert params.std >= 0


def test_fit_funnel_rates_returns_two_normal_params(signals_csv, experiment_csv):
    dates = overlap_dates(signals_csv, experiment_csv)
    p_sig, p_elig = fit_funnel_rates(signals_csv, experiment_csv, dates)
    assert isinstance(p_sig, NormalParams)
    assert isinstance(p_elig, NormalParams)
    # Sanity: TMC populates signals about half the time, eligibility ~30-50%
    assert 0.4 <= p_sig.mean <= 0.6
    assert 0.2 <= p_elig.mean <= 0.7
    assert p_sig.std >= 0
    assert p_elig.std >= 0


def test_fit_joint_cell_pmf(experiment_csv):
    pmf = fit_joint_cell_pmf(experiment_csv)
    assert len(pmf) == 27
    assert abs(sum(pmf.values()) - 1.0) < 1e-9
    top_cell = max(pmf, key=pmf.get)
    assert top_cell[0] == "L" and top_cell[1] == "L"
    assert min(pmf.values()) > 0


def test_fit_merchant_wide_action_truth_has_5_arms(experiment_csv):
    """Treatment quartet + ('control','control')."""
    mwt = fit_merchant_wide_action_truth(experiment_csv)
    assert len(mwt) == 5
    assert ("control", "control") in mwt
    for action, t in mwt.items():
        assert 0.0 < t.cr < 1.0
        assert 0.0 < t.prepaid_rate <= 1.0


def test_fit_signal_action_truth_135_pairs(experiment_csv):
    mwt = fit_merchant_wide_action_truth(experiment_csv)
    sat = fit_signal_action_truth(experiment_csv, merchant_wide=mwt, prior_strength=50.0)
    assert len(sat) == 27 * 5  # 135
    cells = {c for c, _ in sat.keys()}
    assert len(cells) == 27
    for cell in cells:
        assert (cell, ("control", "control")) in sat
    # historical_weight in [0, 1]; well-populated cells have high weight
    weights = [v.historical_weight for v in sat.values()]
    assert all(0.0 <= w <= 1.0 for w in weights)
    assert any(w > 0.5 for w in weights), "expected some well-populated pairs"
    # Sparse pairs shrink toward merchant-wide; near-zero weight should appear.
    assert any(w < 0.3 for w in weights), "expected at least one sparse pair to shrink"


def test_fit_signal_action_truth_default_uses_empirical_when_observed(experiment_csv):
    """Default prior_strength=0: any pair with n>=1 gets observed CR exactly;
    n=0 pairs fall back to merchant-wide. Validates that we don't smooth the
    merchant's data away by default."""
    mwt = fit_merchant_wide_action_truth(experiment_csv)
    sat = fit_signal_action_truth(experiment_csv, merchant_wide=mwt)  # default prior=0
    saw_observed = False
    saw_fallback = False
    for v in sat.values():
        if v.n_requests > 0:
            assert v.historical_weight == 1.0, "n>0 must have weight 1.0 at default prior"
            saw_observed = True
        else:
            assert v.historical_weight == 0.0, "n=0 must have weight 0.0"
            saw_fallback = True
    assert saw_observed, "expected at least one observed pair"
    # n=0 pairs may or may not exist depending on the merchant; just check sanity
    if saw_fallback:
        sparse_crs = {round(v.cr, 6) for v in sat.values() if v.n_requests == 0}
        mw_crs = {round(t.cr, 6) for t in mwt.values()}
        assert sparse_crs.issubset(mw_crs), "n=0 pairs should match a merchant-wide CR"


def test_fit_signal_action_truth_shrinkage_extremes(experiment_csv):
    """n=0 → weight=0 + posterior == merchant-wide; high n → weight near 1."""
    mwt = fit_merchant_wide_action_truth(experiment_csv)
    sat = fit_signal_action_truth(experiment_csv, merchant_wide=mwt, prior_strength=50.0)
    # Find a fully sparse pair (n=0) — empty cells fall back fully to prior.
    sparse = [v for v in sat.values() if v.n_requests == 0]
    if sparse:
        for v in sparse:
            assert v.historical_weight == 0.0
            # Posterior = prior mean — find which arm and compare
            # (We check the first sparse entry against any merchant-wide CR.)
        # At least one mw CR equals one of the sparse CRs (the one that pair maps to).
        sparse_crs = {round(v.cr, 6) for v in sparse}
        mw_crs = {round(t.cr, 6) for t in mwt.values()}
        assert sparse_crs.issubset(mw_crs), "sparse pairs should match a merchant-wide CR"


def test_fit_archetype_tmc(signals_csv, experiment_csv, tmc_flag_meanings):
    arch = fit_archetype(
        merchant_id=22,
        merchant_name="The Man Company",
        signals_csv=signals_csv,
        experiment_csv=experiment_csv,
        flag_meanings=tmc_flag_meanings,
        prior_strength=50.0,
    )
    assert arch.merchant_id == 22
    assert isinstance(arch.daily_total_requests, NormalParams)
    assert arch.daily_total_requests.mean > 0
    assert len(arch.joint_cell_pmf) == 27
    assert len(arch.signal_action_truth) == 27 * 5
    assert len(arch.merchant_wide_action_truth) == 5
    assert ("control", "control") in arch.merchant_wide_action_truth
    assert arch.provenance["prior_strength"] == 50.0
    assert arch.provenance["n_arms_per_cell"] == 5
    # Empirical series persisted in provenance for future refits.
    assert isinstance(arch.provenance["empirical_daily_total"], list)
    assert len(arch.provenance["empirical_daily_total"]) == arch.provenance["n_overlap_days"]
    assert isinstance(arch.provenance["empirical_daily_signal_population_rate"], list)
    assert isinstance(arch.provenance["empirical_daily_eligible_rate"], list)
    assert arch.provenance["fitted_from_history"] is True


def test_fit_signal_marginals(experiment_csv, tmc_flag_meanings):
    pmf, cr = fit_signal_marginals(experiment_csv, tmc_flag_meanings)
    assert set(pmf.keys()) == {"high_aov_perc_processed", "prepaid_perc_processed", "model_risk_flag"}
    assert set(cr.keys()) == set(pmf.keys())
    for sig, dist in pmf.items():
        assert abs(sum(dist.values()) - 1.0) < 1e-9, f"{sig} marginal does not sum to 1"
    for sig, dist in cr.items():
        for value, c in dist.items():
            assert 0.0 <= c <= 1.0, f"{sig}={value} CR={c} out of [0,1]"


def test_fit_archetype_round_trips_to_disk(tmp_path, signals_csv, experiment_csv, tmc_flag_meanings):
    arch = fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)
    p = tmp_path / "tmc.json"
    arch.to_json(p)
    again = Archetype.from_json(p)
    assert again.daily_total_requests == arch.daily_total_requests
    assert again.joint_cell_pmf == arch.joint_cell_pmf
    cell0 = next(iter(arch.joint_cell_pmf))
    assert (
        again.signal_action_truth[(cell0, ("control", "control"))].cr
        == arch.signal_action_truth[(cell0, ("control", "control"))].cr
    )
    # Empirical series survives round-trip.
    assert again.provenance["empirical_daily_total"] == arch.provenance["empirical_daily_total"]
