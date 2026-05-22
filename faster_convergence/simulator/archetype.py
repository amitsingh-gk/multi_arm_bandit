"""Transitional submodule shim. Re-exports the Archetype dataclass + types
from shared/archetype_schema.py so legacy callers using
`from simulator.archetype import ...` keep working through Phases 1-3.

Removed in Phase 3 along with the rest of simulator/.
"""
from shared.archetype_schema import (  # noqa: F401
    Archetype,
    SignalActionTruth,
    ActionTruth,
    NormalParams,
    Cell,
    Action,
    ActionToken,
    ARCHETYPE_SCHEMA_VERSION,
)
