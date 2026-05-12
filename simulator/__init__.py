"""Transitional re-export shim. Real code lives in shared/, archetype_lab/, evaluation/.

This shim exists to keep pre-refactor callers (scripts/, future agents) working
during Phases 1–3. It is deleted in Phase 3 when simulator/ is removed entirely.
"""

from shared.archetype_schema import (
    Archetype,
    SignalActionTruth,
    ActionTruth,
    NormalParams,
)
from archetype_lab.fitting import fit_archetype
from archetype_lab.generator import SimulatorGenerator
from shared.merchant_config import MerchantConfig, V1Config, load_merchant_config
from .runner import run_simulation
from archetype_lab.variants import make_variant

__all__ = [
    "Archetype",
    "SignalActionTruth",
    "ActionTruth",
    "NormalParams",
    "fit_archetype",
    "SimulatorGenerator",
    "MerchantConfig",
    "V1Config",
    "load_merchant_config",
    "run_simulation",
    "make_variant",
]
