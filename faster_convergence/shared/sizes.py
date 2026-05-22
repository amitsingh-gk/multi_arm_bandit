"""Merchant-size tiers: scale an archetype's daily volume to a target req/day.

A size tier is a target absolute volume (req/day) shared across merchants, so
that "small" means the same thing regardless of which merchant we started from.
The scale factor is derived per merchant as
    factor = SIZES[label] / archetype.daily_total_requests.mean.

Only `daily_total_requests` (μ and σ both, proportionally) is scaled.
joint_cell_pmf, signal_action_truth, funnel rates are unchanged: a small
merchant has the same shape as a large one, just less volume. CV is preserved
so size effect is not confounded with noise effect.
"""
from __future__ import annotations

import copy
from typing import Dict

from shared.archetype_schema import Archetype, NormalParams

NATIVE_SIZE = "native"

SIZES: Dict[str, float] = {
    NATIVE_SIZE: 0.0,  # sentinel — use the merchant's fitted μ, no rescaling
    "small": 1000.0,
    "medium": 6500.0,
    "large": 10000.0,
}
DEFAULT_SIZE = NATIVE_SIZE


def scale_factor_for(archetype: Archetype, size: str) -> float:
    """Multiplier that takes the archetype's empirical μ to SIZES[size]."""
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}; expected one of {sorted(SIZES)}")
    if size == NATIVE_SIZE:
        return 1.0
    mu = archetype.daily_total_requests.mean
    if mu <= 0:
        raise ValueError(f"archetype daily_total_requests.mean must be > 0 (got {mu})")
    return SIZES[size] / mu


def scale_archetype(archetype: Archetype, size: str) -> Archetype:
    """Return a deep-copied archetype with daily volume scaled to SIZES[size].

    σ scales proportionally with μ (CV preserved). Provenance is stamped with
    `size = {label, target_volume, factor, original_mean, original_std}` so the
    run is self-describing.
    """
    factor = scale_factor_for(archetype, size)
    out = copy.deepcopy(archetype)
    orig = archetype.daily_total_requests
    if size != NATIVE_SIZE:
        out.daily_total_requests = NormalParams(
            mean=orig.mean * factor,
            std=orig.std * factor,
        )
    out.provenance = dict(out.provenance)  # avoid aliasing
    out.provenance["size"] = {
        "label": size,
        "target_volume": SIZES[size] if size != NATIVE_SIZE else orig.mean,
        "factor": factor,
        "original_mean": orig.mean,
        "original_std": orig.std,
    }
    return out
