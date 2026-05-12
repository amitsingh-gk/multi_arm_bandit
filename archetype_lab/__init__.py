"""Compartment 1: fit archetypes, generate synthetic daily data, manufacture variants. See CLAUDE.md.

Public API:
- fit_archetype: build an Archetype from a merchant's CSVs
- make_variant:  build a synthetic alternate-behavior Archetype from a base
- SimulatorGenerator: draw one simulated day from an Archetype
"""

from .fitting import fit_archetype
from .generator import SimulatorGenerator
from .variants import make_variant

__all__ = ["fit_archetype", "SimulatorGenerator", "make_variant"]
