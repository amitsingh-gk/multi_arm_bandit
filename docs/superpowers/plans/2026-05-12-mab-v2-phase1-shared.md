# MAB_V2 Compartmentalization — Phase 1: `shared/`

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the `shared/` package. Relocate the `Archetype` dataclass and `MerchantConfig` there. Add a `schema_version` field to `Archetype`. Add `shared/paths.py` with new-layout path helpers. Convert `simulator/__init__.py` to a re-export shim so existing callers keep working.

**Architecture:** Pure relocation + one schema addition. `simulator/` keeps existing as a thin re-export layer until Phases 2–3 delete it entirely. Nothing about behavior changes.

**Tech Stack:** Python 3.10+, pytest, dataclasses, pathlib.

**Spec reference:** `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md` §1, §2 (rows for archetype.py + merchant_config.py), §4 Phase 1.

**Verification gate (must hold at the end of this phase):** `pytest -q` from repo root reports the same 46 tests passing, plus ~3 new tests added in this phase for the `schema_version` field and `paths.py`. So target is ~49 passing.

---

### Task 1: Add pyproject.toml declaring the four packages

**Files:**
- Create: `pyproject.toml`

- [ ] **Step 1: Verify there is no existing pyproject.toml**

Run: `ls /Users/amit/Desktop/MAB_V2/pyproject.toml 2>&1`
Expected: `ls: ...: No such file or directory` (proceed) or the file exists (read it and adapt instead of overwriting).

- [ ] **Step 2: Create pyproject.toml**

Create `/Users/amit/Desktop/MAB_V2/pyproject.toml` with:

```toml
[project]
name = "mab-v2"
version = "0.1.0"
description = "MAB_V2 simulator + V1 baseline workspace. See CLAUDE.md."
requires-python = ">=3.10"

[tool.setuptools.packages.find]
where = ["."]
include = ["shared*", "archetype_lab*", "evaluation*", "viz*"]
exclude = ["tests*", "scripts*", "simulator*", "docs*"]

[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"
```

(`simulator*` is excluded because it's the transitional shim and goes away in Phase 3. `archetype_lab`, `evaluation`, `viz` packages don't exist yet — that's fine; `find` only matches what's there.)

- [ ] **Step 3: Verify Python can parse it**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "import tomllib; tomllib.loads(open('pyproject.toml').read())" && echo OK`
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add pyproject.toml
git commit -m "refactor: add pyproject.toml declaring future compartment packages"
```

---

### Task 2: Scaffold the `shared/` package skeleton

**Files:**
- Create: `shared/__init__.py`
- Create: `shared/tests/__init__.py`

- [ ] **Step 1: Create empty package files**

Create `/Users/amit/Desktop/MAB_V2/shared/__init__.py` with content:

```python
"""Cross-cutting schemas, paths, and merchant config. See CLAUDE.md."""
```

Create `/Users/amit/Desktop/MAB_V2/shared/tests/__init__.py` as an empty file.

- [ ] **Step 2: Verify the package imports**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "import shared; print(shared.__doc__)"`
Expected: `Cross-cutting schemas, paths, and merchant config. See CLAUDE.md.`

- [ ] **Step 3: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add shared/__init__.py shared/tests/__init__.py
git commit -m "refactor: scaffold shared/ package skeleton"
```

---

### Task 3: Move `archetype.py` to `shared/archetype_schema.py` and route all callers

**Files:**
- Move: `simulator/archetype.py` → `shared/archetype_schema.py`
- Modify: `simulator/__init__.py:3` (re-export from new location)
- Modify: `simulator/fitting.py:7-9` (`from .archetype` → `from shared.archetype_schema`)
- Modify: `simulator/generator.py:4` (same)
- Modify: `simulator/variants.py:16-18` (same)
- Modify: `simulator/runner.py:16` (same)
- Modify: `tests/test_archetype.py:1-3` (`from simulator.archetype` → `from shared.archetype_schema`)
- Modify: `tests/test_generator.py:4` (same)
- Modify: `tests/test_variants.py:10` (same)
- Modify: `tests/test_fitting.py:12` (same)
- Modify: `tests/test_rules.py:15-17` (same)

(Scripts that import `from simulator.archetype` are left on the shim path — they'll be moved in later phases.)

- [ ] **Step 1: Baseline test run — confirm starting state**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: `46 passed` (or whatever the current count is — record it before changing anything).

- [ ] **Step 2: Move the source file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/archetype.py shared/archetype_schema.py
```

- [ ] **Step 3: Update all internal-simulator imports**

In `simulator/fitting.py`, replace line 7 (`from .archetype import (`) with `from shared.archetype_schema import (`.

In `simulator/generator.py`, replace line 4 (`from .archetype import Archetype, NormalParams`) with `from shared.archetype_schema import Archetype, NormalParams`.

In `simulator/variants.py`, replace line 16 (`from .archetype import (`) with `from shared.archetype_schema import (`.

In `simulator/runner.py`, replace line 16 (`from .archetype import Archetype`) with `from shared.archetype_schema import Archetype`.

- [ ] **Step 4: Update test imports**

In `tests/test_archetype.py`, replace line 1 (`from simulator.archetype import (`) with `from shared.archetype_schema import (`.

In `tests/test_generator.py`, replace line 4 (`from simulator.archetype import Archetype`) with `from shared.archetype_schema import Archetype`.

In `tests/test_variants.py`, replace line 10 (`from simulator.archetype import Archetype, SignalActionTruth, NormalParams`) with `from shared.archetype_schema import Archetype, SignalActionTruth, NormalParams`.

In `tests/test_fitting.py`, replace line 12 (`from simulator.archetype import Archetype, NormalParams`) with `from shared.archetype_schema import Archetype, NormalParams`.

In `tests/test_rules.py`, replace line 15 (`from simulator.archetype import (`) with `from shared.archetype_schema import (`.

- [ ] **Step 5: Convert `simulator/__init__.py` to a partial shim**

Replace the contents of `/Users/amit/Desktop/MAB_V2/simulator/__init__.py` with:

```python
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
```

- [ ] **Step 6: Run full test suite to confirm green**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same test count as Step 1, all passing.

- [ ] **Step 7: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move Archetype dataclass to shared/archetype_schema.py

Pure relocation. simulator/__init__.py is now a partial re-export shim;
internal simulator imports and test imports updated to source from shared.
Scripts still use the simulator shim — they move in later phases."
```

---

### Task 4: Move `merchant_config.py` to `shared/merchant_config.py` and finalize shim

**Files:**
- Move: `simulator/merchant_config.py` → `shared/merchant_config.py`
- Modify: `simulator/__init__.py` (re-export from new location)
- Modify: `tests/conftest.py:10` (`from simulator import load_merchant_config` → `from shared.merchant_config import load_merchant_config`)

(Scripts that import `from simulator import load_merchant_config` stay on the shim — they move in later phases.)

- [ ] **Step 1: Move the source file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/merchant_config.py shared/merchant_config.py
```

- [ ] **Step 2: Update the simulator shim**

Open `/Users/amit/Desktop/MAB_V2/simulator/__init__.py`. Replace the line
`from .merchant_config import MerchantConfig, V1Config, load_merchant_config`
with
`from shared.merchant_config import MerchantConfig, V1Config, load_merchant_config`.

- [ ] **Step 3: Update conftest.py**

Open `/Users/amit/Desktop/MAB_V2/tests/conftest.py`. Replace line 10 (`from simulator import load_merchant_config`) with `from shared.merchant_config import load_merchant_config`.

- [ ] **Step 4: Run full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same test count, all passing.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move MerchantConfig to shared/merchant_config.py

simulator/__init__.py shim now re-exports merchant_config from shared/.
conftest.py imports the new path directly. Scripts still go via shim."
```

---

### Task 5: Add `schema_version` field to `Archetype` (TDD)

**Files:**
- Create: `shared/tests/test_archetype_schema_version.py`
- Modify: `shared/archetype_schema.py` (add field; update to_json / from_json)

**Why:** Phase 4 introduces several cross-compartment artifacts (`scoring.json`, `rule_score.json`, `meta.json`) that all need schema_version stamping. We seed the convention here on the most established artifact. Existing on-disk archetype JSONs predate the field; `from_json` treats absent values as `"1.0"` (one-time grace), and the next `to_json` rewrites it.

- [ ] **Step 1: Write the failing test**

Create `/Users/amit/Desktop/MAB_V2/shared/tests/test_archetype_schema_version.py` with:

```python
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
```

- [ ] **Step 2: Run the test — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_archetype_schema_version.py -v`
Expected: All five tests FAIL (Archetype doesn't have `schema_version` yet).

- [ ] **Step 3: Add the `schema_version` field**

Open `/Users/amit/Desktop/MAB_V2/shared/archetype_schema.py`.

Add a top-level constant near the top of the file (after the imports, before the type aliases):

```python
ARCHETYPE_SCHEMA_VERSION = "1.0"
```

In the `Archetype` dataclass (line ~119), add a new field at the end of the field list (after `provenance`):

```python
    schema_version: str = ARCHETYPE_SCHEMA_VERSION
```

In `_ArchetypeMixin.to_json` (line ~65), add this line to the payload dict immediately after `"merchant_id": self.merchant_id,`:

```python
            "schema_version": self.schema_version,
```

In `_ArchetypeMixin.from_json` (line ~91), add this kwarg to the `cls(...)` call inside the constructor — place it just before `merchant_id=...`:

```python
            schema_version=d.get("schema_version", "1.0"),
```

- [ ] **Step 4: Run the test — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_archetype_schema_version.py -v`
Expected: All five tests PASS.

- [ ] **Step 5: Run the full test suite to confirm no regression**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: previous count + 5 new tests passing.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add shared/archetype_schema.py shared/tests/test_archetype_schema_version.py
git commit -m "feat(shared): add schema_version='1.0' to Archetype JSON

Absent values in legacy archetype JSONs default to '1.0' on read and
get rewritten on next save. Seeds the schema-versioning convention that
Phase 4 extends to scoring.json / rule_score.json / meta.json."
```

---

### Task 6: Relocate `tests/test_archetype.py` to `shared/tests/test_archetype_schema.py`

**Files:**
- Move: `tests/test_archetype.py` → `shared/tests/test_archetype_schema.py`

(Imports in this file were already updated in Task 3. The relocation is now purely a `git mv`.)

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv tests/test_archetype.py shared/tests/test_archetype_schema.py
```

- [ ] **Step 2: Run pytest to confirm the file is still discovered and passes**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_archetype_schema.py -v`
Expected: 5 tests PASS (the original five from `tests/test_archetype.py`).

- [ ] **Step 3: Run full test suite — confirm no regression**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count as Task 5 Step 5, all passing.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: relocate test_archetype.py to shared/tests/test_archetype_schema.py"
```

---

### Task 7: Add `shared/paths.py` (TDD)

**Files:**
- Create: `shared/paths.py`
- Create: `shared/tests/test_paths.py`

**Why:** Consolidates the path conventions for the new directory layout (archetypes at `archetypes/<merchant>/<name>.json`; runs at `runs/<merchant>/<archetype>/<kind>/<ts>/`). Phase 2 will route callers through these helpers; Phase 1 just establishes the contract.

- [ ] **Step 1: Write the failing tests**

Create `/Users/amit/Desktop/MAB_V2/shared/tests/test_paths.py` with:

```python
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
```

- [ ] **Step 2: Run the test — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_paths.py -v`
Expected: all tests FAIL with `ImportError: cannot import name 'archetype_path' from 'shared.paths'` (or `ModuleNotFoundError: No module named 'shared.paths'`).

- [ ] **Step 3: Implement `shared/paths.py`**

Create `/Users/amit/Desktop/MAB_V2/shared/paths.py` with:

```python
"""Path conventions for the new compartmentalized layout.

Single source of truth for where artifacts live. All compartments use these
functions rather than building paths inline so the layout can evolve in one
place. See design spec §3 (storage layout).

Conventions:
  archetypes/<merchant_lower>/<name>.json
  archetypes/<merchant_lower>/<name>.archetype_card.html  (sibling of JSON)
  archetypes/<merchant_lower>/variants/<name>.json
  runs/<merchant_lower>/<archetype>/<kind>/<ts>/
  runs/index.csv

`archetype` here is the same string passed on `--archetype <name>`: either a
plain name (e.g. "base") or "variants/<name>". `kind` is either "baseline"
(V1-only run) or a rule name (e.g. "long_tail_projection").
"""
from __future__ import annotations

from pathlib import Path


def _validate_name(name: str, *, field: str) -> str:
    if not name:
        raise ValueError(f"{field} must be a non-empty string")
    if ".." in name or name.startswith("/"):
        raise ValueError(f"{field}={name!r} would escape the merchant directory")
    return name


def archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetypes/<merchant_lower>/<name>.json`."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetypes" / merchant.lower() / f"{name}.json"


def variant_archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetypes/<merchant_lower>/variants/<name>.json`."""
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetypes" / merchant.lower() / "variants" / f"{name}.json"


def archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve the diagnostic-card path sibling to the archetype JSON."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetypes" / merchant.lower() / f"{name}.archetype_card.html"


def variant_archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetypes" / merchant.lower() / "variants" / f"{name}.archetype_card.html"


def run_dir(
    repo_root: Path,
    merchant: str,
    *,
    archetype: str,
    kind: str,
    ts: str,
) -> Path:
    """Resolve `runs/<merchant_lower>/<archetype>/<kind>/<ts>/`.

    `archetype` may be either a plain name ("base") or a variant path
    ("variants/anti_baseline"). The "variants/" prefix is honored, producing
    `runs/<merchant>/variants/<name>/<kind>/<ts>/`.

    `kind` is "baseline" or a rule name like "long_tail_projection".
    """
    if not archetype:
        raise ValueError("archetype must be a non-empty string")
    if archetype.startswith("/"):
        raise ValueError(f"archetype={archetype!r} would escape the merchant directory")
    if archetype != "variants" and not archetype.startswith("variants/"):
        if ".." in archetype.split("/"):
            raise ValueError(f"archetype={archetype!r} contains '..'")
    _validate_name(kind, field="run kind")
    _validate_name(ts, field="timestamp")
    return Path(repo_root) / "runs" / merchant.lower() / archetype / kind / ts


def runs_index_path(repo_root: Path) -> Path:
    """Resolve the flat catalog `runs/index.csv`."""
    return Path(repo_root) / "runs" / "index.csv"
```

- [ ] **Step 4: Run the test — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_paths.py -v`
Expected: 10 tests PASS.

- [ ] **Step 5: Run the full test suite to confirm no regression**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: previous count + 10 new tests passing.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add shared/paths.py shared/tests/test_paths.py
git commit -m "feat(shared): add shared/paths.py with new-layout path helpers

Functions cover archetype JSON paths, variant archetype paths, archetype
card paths, run dir paths (baseline + rule, base + variant), and the flat
runs/index.csv catalog. Path traversal is rejected for caller safety.

Phase 2 routes callers through these helpers; Phase 1 just establishes
the contract."
```

---

### Task 8: Phase 1 verification gate

**Files:**
- Modify: `pytest.ini` (add `markers` declaration for `smoke` — used in Phase 4 but added now to silence pytest warnings)

- [ ] **Step 1: Read current pytest.ini**

Run: `cat /Users/amit/Desktop/MAB_V2/pytest.ini`
(Inspect contents.)

- [ ] **Step 2: Add the `smoke` marker declaration**

Edit `/Users/amit/Desktop/MAB_V2/pytest.ini`. If it already has a `[pytest]` section, add this line under it:

```
markers =
    smoke: end-to-end pipeline smoke test
```

If it has no `[pytest]` section yet, add the whole stanza. (Preserve any existing settings.)

- [ ] **Step 3: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: all tests pass. Count should be the original 46 + 5 (schema_version tests) + 10 (paths tests) = **61 passing**.

If the count is different, investigate before continuing. Acceptable variance: original test count was actually different — verify by `git log --oneline tests/` to confirm. Unacceptable: tests skipped, failed, or errored.

- [ ] **Step 4: Inspect repo state**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
ls shared/ shared/tests/
git status
```

Expected:
- `shared/` contains `__init__.py`, `archetype_schema.py`, `merchant_config.py`, `paths.py`, `tests/`
- `shared/tests/` contains `__init__.py`, `test_archetype_schema.py`, `test_archetype_schema_version.py`, `test_paths.py`
- `simulator/` no longer contains `archetype.py` or `merchant_config.py`
- `simulator/__init__.py` is the shim
- `git status` is clean (everything committed)

- [ ] **Step 5: Commit the pytest.ini change**

```bash
cd /Users/amit/Desktop/MAB_V2
git add pytest.ini
git commit -m "test: register 'smoke' marker (used by phase 4 smoke test)"
```

- [ ] **Step 6: Open the PR for Phase 1**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git log --oneline origin/main..HEAD
```

If there are uncommitted changes, stop and resolve. If the commits look clean, the engineer creates a PR titled something like:
> `refactor: phase 1 — stand up shared/ package`

with a body summarizing the moves and the new schema_version + paths additions, then merges it before starting Phase 2.

---

## Phase 1 self-review checklist (engineer runs this before opening the PR)

- [ ] `simulator/` no longer contains `archetype.py` or `merchant_config.py`.
- [ ] `simulator/__init__.py` is a thin re-export shim that imports from `shared/` (for the moved modules) and from local modules for the rest.
- [ ] `shared/` contains `__init__.py`, `archetype_schema.py`, `merchant_config.py`, `paths.py`, `tests/`.
- [ ] `shared/tests/` contains test files for the schema (incl. `schema_version`) and paths.
- [ ] `Archetype.schema_version` defaults to `"1.0"`. `to_json` writes it. `from_json` treats absent values as `"1.0"`.
- [ ] `pyproject.toml` declares the future packages (`shared*`, `archetype_lab*`, `evaluation*`, `viz*`) and excludes `simulator*`.
- [ ] `pytest -q` from repo root: 61 passing, 0 failing, 0 skipped, 0 errors.
- [ ] No file in `simulator/`, `tests/`, or `shared/` imports `from simulator.archetype` or `from simulator.merchant_config` anymore. Scripts still do — that's fine, they move in later phases.

---

## What's still TODO after Phase 1 (handled by later phases)

- `archetypes/<merchant>.json` files have NOT been moved to `archetypes/<merchant>/base.json` yet. Phase 2 does that.
- `MerchantConfig.archetype_path`, `MerchantConfig.variants_dir`, etc. properties still point at the OLD layout. They get deprecated and removed in Phase 2 once callers route through `shared.paths`.
- `shared/run_schema.py` (scoring.json / rule_score.json / meta.json schemas) — added in Phase 4 when actually used.
- No viz, no scoring math separation — Phase 4.
- `simulator/` directory still exists. Phase 3 deletes it.
- `scripts/` directory still exists. Phase 4 deletes it.
- No new CLI invocations work yet; old `python scripts/fit_archetype.py --merchant TMC` still works unchanged because the shim is in place.

Proceed to `2026-05-12-mab-v2-phase2-archetype-lab.md` after this PR merges.
