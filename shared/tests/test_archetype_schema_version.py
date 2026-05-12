"""Tests for the schema_version field on Archetype JSON artifacts.

The field stamps each cross-compartment artifact so different compartments
can be versioned independently. See spec §5 (Schema versioning).
"""
import json
from pathlib import Path

from shared.archetype_schema import (
    Archetype,
    NormalParams,
    SignalActionTruth,
    ActionTruth,
)


def _minimal_archetype(**overrides) -> Archetype:
    base = dict(
        merchant_id=22,
        merchant_name="TMC",
        flag_meanings={"S1": "high_aov_perc_processed"},
        daily_total_requests=NormalParams(mean=1000.0, std=100.0),
        daily_signal_population_rate=NormalParams(mean=0.5, std=0.05),
        daily_eligible_among_populated_rate=NormalParams(mean=0.4, std=0.05),
        joint_cell_pmf={("L", "L", "M"): 1.0},
        signal_marginal_pmf={},
        signal_cr_marginal={},
        signal_action_truth={(("L", "L", "M"), (1, 0)): SignalActionTruth(0.14, 1.0, 100, 1.0)},
        merchant_wide_action_truth={(0, 0): ActionTruth(0.20, 1.0)},
        provenance={},
    )
    base.update(overrides)
    return Archetype(**base)


def test_archetype_defaults_schema_version_to_1_0():
    a = _minimal_archetype()
    assert a.schema_version == "1.0"


def test_to_json_writes_schema_version(tmp_path: Path):
    a = _minimal_archetype()
    p = tmp_path / "a.json"
    a.to_json(p)
    payload = json.loads(p.read_text())
    assert payload["schema_version"] == "1.0"


def test_from_json_reads_schema_version(tmp_path: Path):
    a = _minimal_archetype()
    p = tmp_path / "a.json"
    a.to_json(p)
    b = Archetype.from_json(p)
    assert b.schema_version == "1.0"


def test_from_json_grace_on_absent_schema_version(tmp_path: Path):
    """Legacy archetype JSONs written before schema_version existed
    must still load. Absent field defaults to '1.0'."""
    a = _minimal_archetype()
    p = tmp_path / "legacy.json"
    a.to_json(p)
    payload = json.loads(p.read_text())
    del payload["schema_version"]
    p.write_text(json.dumps(payload))

    b = Archetype.from_json(p)
    assert b.schema_version == "1.0"


def test_round_trip_persists_schema_version_through_resave(tmp_path: Path):
    """Loading a legacy JSON without schema_version and then saving it
    must produce a file with schema_version='1.0' on disk."""
    a = _minimal_archetype()
    p = tmp_path / "legacy.json"
    a.to_json(p)
    payload = json.loads(p.read_text())
    del payload["schema_version"]
    p.write_text(json.dumps(payload))

    b = Archetype.from_json(p)
    p2 = tmp_path / "resaved.json"
    b.to_json(p2)
    assert json.loads(p2.read_text())["schema_version"] == "1.0"
