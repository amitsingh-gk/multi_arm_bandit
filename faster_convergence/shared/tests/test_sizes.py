"""Tests for shared/sizes.py — size-tier archetype scaling."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from shared.archetype_schema import Archetype, NormalParams
from shared.sizes import SIZES, DEFAULT_SIZE, scale_archetype, scale_factor_for


REPO = Path(__file__).resolve().parents[2]
TMC_BASE = REPO / "archetype_lab" / "archetypes" / "tmc" / "base.json"


@pytest.fixture
def tmc_archetype() -> Archetype:
    if not TMC_BASE.exists():
        pytest.skip(f"{TMC_BASE} not present")
    return Archetype.from_json(TMC_BASE)


def test_sizes_registry_has_three_tiers():
    assert set(SIZES) == {"small", "medium", "large"}
    assert SIZES["small"] < SIZES["medium"] < SIZES["large"]
    assert DEFAULT_SIZE == "medium"


def test_scale_factor_unknown_size_raises(tmc_archetype):
    with pytest.raises(ValueError, match="unknown size"):
        scale_factor_for(tmc_archetype, "huge")


def test_scale_factor_matches_target_over_mean(tmc_archetype):
    mu = tmc_archetype.daily_total_requests.mean
    for label, target in SIZES.items():
        assert scale_factor_for(tmc_archetype, label) == pytest.approx(target / mu)


def test_scale_archetype_hits_target_mean(tmc_archetype):
    for label, target in SIZES.items():
        scaled = scale_archetype(tmc_archetype, label)
        assert scaled.daily_total_requests.mean == pytest.approx(target)


def test_scale_archetype_preserves_cv(tmc_archetype):
    """σ scales proportionally with μ, so CV (σ/μ) is invariant across sizes."""
    orig = tmc_archetype.daily_total_requests
    cv = orig.std / orig.mean
    for label in SIZES:
        scaled = scale_archetype(tmc_archetype, label)
        new = scaled.daily_total_requests
        assert new.std / new.mean == pytest.approx(cv)


def test_scale_archetype_leaves_pmfs_and_truth_unchanged(tmc_archetype):
    scaled = scale_archetype(tmc_archetype, "small")
    # joint cell PMF
    assert scaled.joint_cell_pmf == tmc_archetype.joint_cell_pmf
    # signal-action truth: same keys, same CR + prepaid_rate values
    assert set(scaled.signal_action_truth) == set(tmc_archetype.signal_action_truth)
    for key, truth in scaled.signal_action_truth.items():
        orig_truth = tmc_archetype.signal_action_truth[key]
        assert truth.cr == orig_truth.cr
        assert truth.prepaid_rate == orig_truth.prepaid_rate
    # funnel rates: not size-dependent
    assert scaled.daily_signal_population_rate == tmc_archetype.daily_signal_population_rate
    assert scaled.daily_eligible_among_populated_rate == tmc_archetype.daily_eligible_among_populated_rate


def test_scale_archetype_does_not_mutate_input(tmc_archetype):
    before_mean = tmc_archetype.daily_total_requests.mean
    before_std = tmc_archetype.daily_total_requests.std
    _ = scale_archetype(tmc_archetype, "small")
    assert tmc_archetype.daily_total_requests.mean == before_mean
    assert tmc_archetype.daily_total_requests.std == before_std
    assert "size" not in tmc_archetype.provenance


def test_scale_archetype_stamps_provenance(tmc_archetype):
    scaled = scale_archetype(tmc_archetype, "large")
    assert "size" in scaled.provenance
    s = scaled.provenance["size"]
    assert s["label"] == "large"
    assert s["target_volume"] == SIZES["large"]
    assert s["factor"] == pytest.approx(SIZES["large"] / tmc_archetype.daily_total_requests.mean)
    assert s["original_mean"] == tmc_archetype.daily_total_requests.mean
    assert s["original_std"] == tmc_archetype.daily_total_requests.std


def test_scale_archetype_zero_mean_raises():
    arch = Archetype(
        merchant_id="x", merchant_name="x", flag_meanings={"S1": "a", "S2": "b", "S3": "c"},
        daily_total_requests=NormalParams(mean=0.0, std=0.0),
        daily_signal_population_rate=NormalParams(mean=1.0, std=0.0),
        daily_eligible_among_populated_rate=NormalParams(mean=1.0, std=0.0),
        joint_cell_pmf={}, signal_marginal_pmf={}, signal_cr_marginal={},
        signal_action_truth={}, merchant_wide_action_truth={},
        provenance={},
    )
    with pytest.raises(ValueError, match="must be > 0"):
        scale_archetype(arch, "small")
