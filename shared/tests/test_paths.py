"""Tests for shared/paths.py path conventions.

Layout per design spec §3:
  archetype_lab/archetypes/<merchant_lower>/<name>.json
  archetype_lab/archetypes/<merchant_lower>/variants/<name>.json
  runs/<merchant_lower>/<archetype>/baseline/<ts>/
  runs/<merchant_lower>/<archetype>/<rule_name>/<ts>/
"""
from pathlib import Path

import pytest

from datetime import date

from shared.paths import (
    RUN_NAME_PATTERN,
    archetype_path,
    archetype_card_path,
    latest_run_dir,
    next_run_name,
    run_dir,
    runs_index_path,
    variant_archetype_path,
)


REPO = Path("/some/repo")


def test_archetype_path_uses_merchant_lower():
    assert archetype_path(REPO, "TMC", "base") == REPO / "archetype_lab" / "archetypes" / "tmc" / "base.json"


def test_archetype_path_handles_non_default_name():
    assert archetype_path(REPO, "TMC", "base_no_shrinkage") == REPO / "archetype_lab" / "archetypes" / "tmc" / "base_no_shrinkage.json"


def test_variant_archetype_path():
    p = variant_archetype_path(REPO, "TMC", "anti_baseline")
    assert p == REPO / "archetype_lab" / "archetypes" / "tmc" / "variants" / "anti_baseline.json"


def test_archetype_card_path_sits_next_to_json():
    p = archetype_card_path(REPO, "TMC", "base")
    assert p == REPO / "archetype_lab" / "archetypes" / "tmc" / "base.archetype_card.html"


def test_run_dir_baseline():
    p = run_dir(REPO, "TMC", archetype="base", kind="baseline", ts="2026-05-12T14-00")
    assert p == REPO / "runs" / "tmc" / "base" / "baseline" / "2026-05-12T14-00"


def test_run_dir_rule():
    p = run_dir(REPO, "TMC", archetype="base", kind="long_tail_projection", ts="2026-05-12T14-00")
    assert p == REPO / "runs" / "tmc" / "base" / "long_tail_projection" / "2026-05-12T14-00"


def test_run_dir_variant_archetype():
    """When archetype is 'variants/<name>', the run dir nests one level deeper."""
    p = run_dir(REPO, "TMC", archetype="variants/anti_baseline", kind="baseline", ts="2026-05-12T14-00")
    assert p == REPO / "runs" / "tmc" / "variants" / "anti_baseline" / "baseline" / "2026-05-12T14-00"


def test_runs_index_path():
    assert runs_index_path(REPO) == REPO / "runs" / "index.csv"


def test_archetype_path_rejects_empty_name():
    with pytest.raises(ValueError):
        archetype_path(REPO, "TMC", "")


def test_archetype_path_rejects_path_traversal():
    """Defense: a malicious 'name' like '../escape' must not let callers escape the merchant dir."""
    with pytest.raises(ValueError):
        archetype_path(REPO, "TMC", "../escape")


def test_run_dir_rejects_traversal_in_archetype():
    """The archetype arg accepts either 'base' or 'variants/<name>'. Both paths
    must reject '..' anywhere in the value, including past the 'variants/' prefix."""
    with pytest.raises(ValueError):
        run_dir(REPO, "TMC", archetype="../escape", kind="baseline", ts="2026-05-12T14-00")
    with pytest.raises(ValueError):
        run_dir(REPO, "TMC", archetype="variants/../escape", kind="baseline", ts="2026-05-12T14-00")


def test_run_dir_rejects_traversal_in_kind_or_ts():
    with pytest.raises(ValueError):
        run_dir(REPO, "TMC", archetype="base", kind="..", ts="2026-05-12T14-00")
    with pytest.raises(ValueError):
        run_dir(REPO, "TMC", archetype="base", kind="baseline", ts="../escape")


def test_run_name_pattern_accepts_new_format():
    assert RUN_NAME_PATTERN.match("2026-05-12_run_01")
    assert RUN_NAME_PATTERN.match("2026-05-12_run_99")
    assert not RUN_NAME_PATTERN.match("2026-05-12T14-00-00Z")
    assert not RUN_NAME_PATTERN.match("2026-05-12_run_1")     # not zero-padded
    assert not RUN_NAME_PATTERN.match("2026-05-12_run_100")    # 3 digits not supported
    assert not RUN_NAME_PATTERN.match("hard_stop")


def test_next_run_name_starts_at_01_when_dir_empty(tmp_path):
    name = next_run_name(tmp_path, today=date(2026, 5, 12))
    assert name == "2026-05-12_run_01"


def test_next_run_name_increments_within_same_day(tmp_path):
    today = date(2026, 5, 12)
    (tmp_path / "2026-05-12_run_01").mkdir()
    (tmp_path / "2026-05-12_run_02").mkdir()
    assert next_run_name(tmp_path, today=today) == "2026-05-12_run_03"


def test_next_run_name_ignores_other_dates(tmp_path):
    (tmp_path / "2026-05-11_run_05").mkdir()  # yesterday — doesn't count
    (tmp_path / "2026-05-12_run_01").mkdir()  # today — counts
    (tmp_path / "_summary").mkdir()           # unrelated — ignored
    assert next_run_name(tmp_path, today=date(2026, 5, 12)) == "2026-05-12_run_02"


def test_next_run_name_handles_missing_parent(tmp_path):
    missing = tmp_path / "does-not-exist"
    assert next_run_name(missing, today=date(2026, 5, 12)) == "2026-05-12_run_01"


def test_latest_run_dir_returns_lex_max(tmp_path):
    (tmp_path / "2026-05-11_run_07").mkdir()
    (tmp_path / "2026-05-12_run_02").mkdir()
    (tmp_path / "2026-05-12_run_10").mkdir()
    (tmp_path / "_summary").mkdir()           # ignored by filter
    latest = latest_run_dir(tmp_path)
    assert latest is not None and latest.name == "2026-05-12_run_10"


def test_latest_run_dir_none_when_no_match(tmp_path):
    (tmp_path / "_summary").mkdir()
    (tmp_path / "some_other").mkdir()
    assert latest_run_dir(tmp_path) is None
    assert latest_run_dir(tmp_path / "missing") is None
