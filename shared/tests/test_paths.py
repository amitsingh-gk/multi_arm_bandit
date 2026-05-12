"""Tests for shared/paths.py path conventions.

Layout per design spec §3:
  archetypes/<merchant_lower>/<name>.json
  archetypes/<merchant_lower>/variants/<name>.json
  runs/<merchant_lower>/<archetype>/baseline/<ts>/
  runs/<merchant_lower>/<archetype>/<rule_name>/<ts>/
"""
from pathlib import Path

import pytest

from shared.paths import (
    archetype_path,
    variant_archetype_path,
    archetype_card_path,
    run_dir,
    runs_index_path,
)


REPO = Path("/some/repo")


def test_archetype_path_uses_merchant_lower():
    assert archetype_path(REPO, "TMC", "base") == REPO / "archetypes" / "tmc" / "base.json"


def test_archetype_path_handles_non_default_name():
    assert archetype_path(REPO, "TMC", "base_no_shrinkage") == REPO / "archetypes" / "tmc" / "base_no_shrinkage.json"


def test_variant_archetype_path():
    p = variant_archetype_path(REPO, "TMC", "anti_baseline")
    assert p == REPO / "archetypes" / "tmc" / "variants" / "anti_baseline.json"


def test_archetype_card_path_sits_next_to_json():
    p = archetype_card_path(REPO, "TMC", "base")
    assert p == REPO / "archetypes" / "tmc" / "base.archetype_card.html"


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
