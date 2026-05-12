"""TMC archetype simulator. See docs/superpowers/specs/2026-05-01-tmc-archetype-synthetic-data-design.md."""

from .archetype import Archetype, SignalActionTruth, ActionTruth, NormalParams
from .fitting import fit_archetype
from .generator import SimulatorGenerator
from .merchant_config import MerchantConfig, V1Config, load_merchant_config
from .runner import run_simulation
from .variants import make_variant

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
