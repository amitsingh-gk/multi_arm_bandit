# MAB_V2 Compartmentalization — Phase 2: `archetype_lab/`

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the `archetype_lab/` package. Move fitting, generator, and variants there. Migrate the on-disk archetype layout from `archetypes/<merchant>.json` to `archetypes/<merchant>/<name>.json`. Update `MerchantConfig` path properties to return the new layout. Move the three archetype-building CLI scripts. Move four test files.

**Architecture:** Compartment-1 stands up. `simulator/` still exists as a shim; the on-disk migration and updated `MerchantConfig` properties keep all unmoved scripts working transparently.

**Prerequisite:** Phase 1 PR is merged.

**Verification gate:** `pytest -q` from repo root passes (61+ tests). `python -m archetype_lab.cli.fit --merchant TMC --name base` re-fits the archetype and produces a JSON equal to the pre-migration one (modulo `provenance.fit_date`).

**Spec reference:** `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md` §2 (relevant rows) + §4 Phase 2.

---

### Task 1: Migrate existing archetypes on disk to new layout

**Files:**
- Move: `archetypes/tmc.json` → `archetypes/tmc/base.json`
- Move: `archetypes/variants/tmc/<each>.json` → `archetypes/tmc/variants/<each>.json` (6 files)
- Delete: `archetypes/variants/` (empty after move)

**Why first:** subsequent tasks change code that reads/writes archetype paths. The on-disk layout flip needs to be in lockstep with the property changes (next task) so that nothing reads a stale path mid-phase.

- [ ] **Step 1: Verify the pre-migration state**

Run: `ls /Users/amit/Desktop/MAB_V2/archetypes/`
Expected: `tmc.json` and `variants/` directory.

Run: `ls /Users/amit/Desktop/MAB_V2/archetypes/variants/tmc/`
Expected: a list of `*.json` files (the variants).

- [ ] **Step 2: Move the base archetype**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
mkdir -p archetypes/tmc
git mv archetypes/tmc.json archetypes/tmc/base.json
```

- [ ] **Step 3: Move the variant archetypes**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
mkdir -p archetypes/tmc/variants
for f in archetypes/variants/tmc/*.json; do
    name=$(basename "$f")
    git mv "$f" "archetypes/tmc/variants/$name"
done
```

- [ ] **Step 4: Remove the now-empty old variants dir**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
rmdir archetypes/variants/tmc
rmdir archetypes/variants
```

(Both should be empty. If `rmdir` errors, investigate — there should be nothing left in those dirs.)

- [ ] **Step 5: Verify new layout**

Run:
```bash
ls /Users/amit/Desktop/MAB_V2/archetypes/
ls /Users/amit/Desktop/MAB_V2/archetypes/tmc/
ls /Users/amit/Desktop/MAB_V2/archetypes/tmc/variants/
```

Expected:
- `archetypes/` contains only `tmc/`.
- `archetypes/tmc/` contains `base.json` and `variants/`.
- `archetypes/tmc/variants/` contains the 6 variant JSONs.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: migrate archetypes on-disk to per-merchant subdir layout

archetypes/tmc.json -> archetypes/tmc/base.json
archetypes/variants/tmc/<name>.json -> archetypes/tmc/variants/<name>.json

Code-side MerchantConfig property updates follow in next commit; tests
remain green because no test reads these paths directly yet."
```

---

### Task 2: Update `MerchantConfig` path properties to new layout (TDD)

**Files:**
- Modify: `shared/merchant_config.py` (the four path properties)
- Create: `shared/tests/test_merchant_config_paths.py`

**Why:** The path properties (`archetype_path`, `variants_dir`, `runs_dir`, `variant_runs_dir`) are called from ~9 scripts. Updating them in one place flips every unmoved script to the new layout without script-by-script churn. The properties hard-code `name="base"` since they can't take parameters.

- [ ] **Step 1: Write the failing tests**

Create `/Users/amit/Desktop/MAB_V2/shared/tests/test_merchant_config_paths.py` with:

```python
"""Tests that MerchantConfig path properties return the NEW layout
post-Phase-2 migration:

  archetype_path     -> archetypes/<merchant>/base.json
  variants_dir       -> archetypes/<merchant>/variants/
  runs_dir           -> runs/<merchant>/base/baseline/
  variant_runs_dir   -> runs/<merchant>/variants/

These properties hard-code 'base' as the archetype name. Callers that want
non-default archetypes should use shared.paths functions directly.
"""
from pathlib import Path

from shared.merchant_config import MerchantConfig, V1Config


def _cfg(repo_root: Path) -> MerchantConfig:
    return MerchantConfig(
        merchant_dir=repo_root / "data" / "TMC",
        merchant_id=22,
        merchant_name="The Man Company",
        flag_meanings={},
        experiment_start_date=__import__("datetime").date(2025, 1, 1),
        experiment_end_date=__import__("datetime").date(2025, 1, 14),
        v1=V1Config("conversion_rate", "prepaid", 0.01, 0.015, 200, 0.2),
    )


def test_archetype_path_uses_base_under_per_merchant_subdir(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.archetype_path == tmp_path / "archetypes" / "tmc" / "base.json"


def test_variants_dir_under_per_merchant_subdir(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.variants_dir == tmp_path / "archetypes" / "tmc" / "variants"


def test_runs_dir_uses_base_baseline(tmp_path: Path):
    """Equivalent of old runs/<merchant>/<ts>/ now lives at
    runs/<merchant>/base/baseline/<ts>/.
    """
    cfg = _cfg(tmp_path)
    assert cfg.runs_dir == tmp_path / "runs" / "tmc" / "base" / "baseline"


def test_variant_runs_dir_under_per_merchant_subdir(tmp_path: Path):
    """Old runs/variants/<merchant>/<variant>/<ts>/ now lives at
    runs/<merchant>/variants/<variant>/baseline/<ts>/ (kind appended by caller).
    """
    cfg = _cfg(tmp_path)
    assert cfg.variant_runs_dir == tmp_path / "runs" / "tmc" / "variants"
```

- [ ] **Step 2: Run the tests — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_merchant_config_paths.py -v`
Expected: all four tests FAIL (current properties return the old layout).

- [ ] **Step 3: Update `shared/merchant_config.py`**

Open `/Users/amit/Desktop/MAB_V2/shared/merchant_config.py`. Replace the four path-property definitions (currently around lines 55–68) with:

```python
    @property
    def archetype_path(self) -> Path:
        """Resolves to the merchant's default 'base' archetype.

        Callers wanting non-default archetypes (e.g. 'base_no_shrinkage') should
        call shared.paths.archetype_path(repo, merchant, name) directly.
        """
        return self.merchant_dir.parent.parent / "archetypes" / self.merchant_dir.name.lower() / "base.json"

    @property
    def variants_dir(self) -> Path:
        """Resolves to archetypes/<merchant>/variants/ (new per-merchant layout)."""
        return self.merchant_dir.parent.parent / "archetypes" / self.merchant_dir.name.lower() / "variants"

    @property
    def runs_dir(self) -> Path:
        """Resolves to runs/<merchant>/base/baseline/.

        The historical pattern `cfg.runs_dir / <ts>` continues to work and now
        writes to the new layout's baseline subtree.
        """
        return self.merchant_dir.parent.parent / "runs" / self.merchant_dir.name.lower() / "base" / "baseline"

    @property
    def variant_runs_dir(self) -> Path:
        """Resolves to runs/<merchant>/variants/.

        Callers append `<variant_name>/<kind>/<ts>` to produce the full run dir.
        """
        return self.merchant_dir.parent.parent / "runs" / self.merchant_dir.name.lower() / "variants"
```

- [ ] **Step 4: Run the tests — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_merchant_config_paths.py -v`
Expected: all four tests PASS.

- [ ] **Step 5: Run the FULL test suite to confirm no regression**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: prior count + 4 = ~65 passing.

- [ ] **Step 6: Smoke-test the still-living scripts**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python scripts/run_baseline.py --merchant TMC --max-days 5 --seed 42 --no-compare 2>&1 | tail -20
```

Expected: a run completes; output lands under `runs/tmc/base/baseline/<ts>/`. If it fails with archetype-not-found, investigate — likely Task 1 was incomplete.

(If `--no-compare` is not yet a flag on the current run_baseline, omit it and let the auto-compare run; it should still work because compare_to_prod.py uses `cfg.runs_dir` too.)

- [ ] **Step 7: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add shared/merchant_config.py shared/tests/test_merchant_config_paths.py
git commit -m "refactor(shared): MerchantConfig path properties return new layout

archetype_path -> archetypes/<merchant>/base.json
variants_dir   -> archetypes/<merchant>/variants/
runs_dir       -> runs/<merchant>/base/baseline/
variant_runs_dir -> runs/<merchant>/variants/

Unmoved scripts continue to work because their cfg.<path> calls now
route to the new layout transparently. Phase-4 scripts that need
non-'base' archetypes will call shared.paths functions directly."
```

---

### Task 3: Scaffold `archetype_lab/` skeleton

**Files:**
- Create: `archetype_lab/__init__.py`
- Create: `archetype_lab/cli/__init__.py`
- Create: `archetype_lab/tests/__init__.py`

- [ ] **Step 1: Create the package files**

Create `/Users/amit/Desktop/MAB_V2/archetype_lab/__init__.py` with:

```python
"""Compartment 1: fit archetypes, generate synthetic daily data, manufacture variants.

Public API:
- fit_archetype: build an Archetype from a merchant's CSVs
- make_variant:  build a synthetic alternate-behavior Archetype from a base
- SimulatorGenerator: draw one simulated day from an Archetype

See CLAUDE.md for usage.
"""

from .fitting import fit_archetype
from .generator import SimulatorGenerator
from .variants import make_variant

__all__ = ["fit_archetype", "SimulatorGenerator", "make_variant"]
```

(The imports will resolve once Tasks 4–6 land. For now this file is committed empty; populate it in Task 6 after the modules are in place.)

Create `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/__init__.py` and `/Users/amit/Desktop/MAB_V2/archetype_lab/tests/__init__.py` as empty files.

- [ ] **Step 2: Use a temporarily-empty __init__.py**

Because Tasks 4–6 are about to move the source modules, write the `archetype_lab/__init__.py` content above but **comment out the imports** for now to keep the package importable during the intermediate states:

```python
"""Compartment 1: fit archetypes, generate synthetic daily data, manufacture variants. See CLAUDE.md."""

# Re-exports will be enabled after Tasks 4–6 land their modules:
# from .fitting import fit_archetype
# from .generator import SimulatorGenerator
# from .variants import make_variant
```

- [ ] **Step 3: Verify import**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "import archetype_lab; print('ok')"`
Expected: `ok`.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add archetype_lab/__init__.py archetype_lab/cli/__init__.py archetype_lab/tests/__init__.py
git commit -m "refactor: scaffold archetype_lab/ skeleton"
```

---

### Task 4: Move `fitting.py` to `archetype_lab/fitting.py`

**Files:**
- Move: `simulator/fitting.py` → `archetype_lab/fitting.py`
- Modify: `simulator/__init__.py` (re-export from new location)

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/fitting.py archetype_lab/fitting.py
```

- [ ] **Step 2: Update the simulator shim**

Open `/Users/amit/Desktop/MAB_V2/simulator/__init__.py`. Replace
`from .fitting import fit_archetype`
with
`from archetype_lab.fitting import fit_archetype`.

- [ ] **Step 3: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count as Task 2 Step 5, all passing.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move simulator/fitting.py -> archetype_lab/fitting.py"
```

---

### Task 5: Move `generator.py` to `archetype_lab/generator.py`

**Files:**
- Move: `simulator/generator.py` → `archetype_lab/generator.py`
- Modify: `simulator/__init__.py` (re-export)
- Modify: `simulator/runner.py:17` (`from .generator import SimulatorGenerator` → `from archetype_lab.generator import SimulatorGenerator`)

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/generator.py archetype_lab/generator.py
```

- [ ] **Step 2: Update simulator shim and runner**

Open `/Users/amit/Desktop/MAB_V2/simulator/__init__.py`. Replace
`from .generator import SimulatorGenerator`
with
`from archetype_lab.generator import SimulatorGenerator`.

Open `/Users/amit/Desktop/MAB_V2/simulator/runner.py`. Find line 17 (`from .generator import SimulatorGenerator`). Replace with `from archetype_lab.generator import SimulatorGenerator`.

- [ ] **Step 3: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move simulator/generator.py -> archetype_lab/generator.py"
```

---

### Task 6: Move `variants.py` to `archetype_lab/variants.py` and enable archetype_lab re-exports

**Files:**
- Move: `simulator/variants.py` → `archetype_lab/variants.py`
- Modify: `simulator/__init__.py` (re-export)
- Modify: `archetype_lab/__init__.py` (un-comment the re-exports)

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/variants.py archetype_lab/variants.py
```

- [ ] **Step 2: Update simulator shim**

Open `/Users/amit/Desktop/MAB_V2/simulator/__init__.py`. Replace
`from .variants import make_variant`
with
`from archetype_lab.variants import make_variant`.

- [ ] **Step 3: Enable archetype_lab re-exports**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/__init__.py`. Replace the contents with:

```python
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
```

- [ ] **Step 4: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 5: Verify the new package imports cleanly**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "from archetype_lab import fit_archetype, make_variant, SimulatorGenerator; print('ok')"`
Expected: `ok`.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move simulator/variants.py -> archetype_lab/variants.py

archetype_lab.__init__ now re-exports the full public API:
fit_archetype, make_variant, SimulatorGenerator."
```

---

### Task 7: Move `scripts/fit_archetype.py` → `archetype_lab/cli/fit.py` with `--name` flag

**Files:**
- Move + rewrite: `scripts/fit_archetype.py` → `archetype_lab/cli/fit.py`

**Why:** First compartment CLI. Adds `--name` (defaults to `"base"`) so multiple archetypes can coexist for the same merchant. Uses `shared.paths.archetype_path` rather than `cfg.archetype_path` so non-default names work.

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv scripts/fit_archetype.py archetype_lab/cli/fit.py
```

- [ ] **Step 2: Rewrite the moved file**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/fit.py` and replace its contents with:

```python
"""Fit a merchant archetype from data/<MERCHANT>/{signals,experiment}.csv.

Usage:
    python -m archetype_lab.cli.fit --merchant TMC --name base
    python -m archetype_lab.cli.fit --merchant TMC --name base_no_shrinkage --prior-strength 0

Reads `data/<merchant>/config.json` for merchant_id, name, flag_meanings, and
experiment_end_date. Writes `archetypes/<merchant_lower>/<name>.json`.
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config
from shared.paths import archetype_path
from archetype_lab.fitting import fit_archetype


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--name", default="base",
                        help="Archetype name; output goes to archetypes/<merchant>/<name>.json (default: base)")
    parser.add_argument("--prior-strength", type=float, default=0.0,
                        help="Beta-Binomial shrinkage toward merchant-wide. Default 0 (no shrinkage).")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)

    arch = fit_archetype(
        merchant_id=cfg.merchant_id,
        merchant_name=cfg.merchant_name,
        signals_csv=cfg.signals_csv,
        experiment_csv=cfg.experiment_csv,
        flag_meanings=cfg.flag_meanings,
        prior_strength=args.prior_strength,
        experiment_end_date=cfg.experiment_end_date,
    )

    out = archetype_path(REPO, args.merchant, args.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    arch.to_json(out)
    print(f"wrote {out}")
    print(f"  merchant           = {cfg.merchant_name} (id={cfg.merchant_id})")
    print(f"  overlap days       = {arch.provenance['n_overlap_days']}")
    print(f"  daily_total mean   = {arch.daily_total_requests.mean:,.0f}")
    print(f"  daily_total std    = {arch.daily_total_requests.std:,.0f}")
    print(f"  signal_pop  mean   = {arch.daily_signal_population_rate.mean:.3f}")
    print(f"  eligible    mean   = {arch.daily_eligible_among_populated_rate.mean:.3f}")
    print(f"  arms (incl ctrl)   = {len(arch.merchant_wide_action_truth)} (expect 5)")
    print(f"  signal_action prs  = {len(arch.signal_action_truth)} (expect 27 * 5 = 135)")
    print(f"  empirical agg CR   = {arch.provenance['empirical_aggregate_cr']:.4f}")
    fs = arch.fidelity_summary()
    print(f"  fidelity:")
    print(f"    weighted historical fraction = {fs['weighted_historical_fraction']:.3f}")
    print(f"    low-weight pairs (<0.3)      = {fs['low_weight_pairs']} / {fs['n_signal_action_pairs']}")
    print(f"    low-weight traffic share     = {fs['low_weight_traffic_share']:.3f}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Smoke-test the new CLI**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m archetype_lab.cli.fit --merchant TMC --name base 2>&1 | tail -15
```

Expected: prints "wrote archetypes/tmc/base.json" and the fidelity summary. The file is overwritten with a fresh fit (re-fitting should produce a near-identical archetype modulo `provenance.fit_date`).

- [ ] **Step 4: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(archetype_lab): move scripts/fit_archetype.py -> archetype_lab/cli/fit.py

Adds --name flag (default 'base'). Output goes to archetypes/<merchant>/<name>.json
via shared.paths.archetype_path. CLI invocation:
    python -m archetype_lab.cli.fit --merchant TMC --name base"
```

---

### Task 8: Move `scripts/design_variants.py` → `archetype_lab/cli/design_variants.py`

**Files:**
- Move: `scripts/design_variants.py` → `archetype_lab/cli/design_variants.py`
- Modify: the moved file's imports + sys.path

**Why:** Lift-and-shift; logic stays the same (it writes `data/<merchant>/variants_spec.json` and `data/<merchant>/variant_winners_grid.csv`, both of which are in `data/`, unchanged by the refactor).

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv scripts/design_variants.py archetype_lab/cli/design_variants.py
```

- [ ] **Step 2: Update path discovery + imports**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/design_variants.py`. The file currently uses `REPO = Path(__file__).resolve().parents[1]` — that worked when it lived in `scripts/`. After moving to `archetype_lab/cli/`, the parent depth is 2:

Replace the `REPO = ...` line with:
```python
REPO = Path(__file__).resolve().parents[2]
```

Replace any `from simulator import load_merchant_config` with:
```python
from shared.merchant_config import load_merchant_config
```

Replace any `from simulator.archetype import ...` with:
```python
from shared.archetype_schema import ...
```

Update the file's module docstring `Usage:` line to:
```
    python -m archetype_lab.cli.design_variants --merchant TMC
```

- [ ] **Step 3: Smoke-test**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -m archetype_lab.cli.design_variants --merchant TMC 2>&1 | tail -10`
Expected: prints output saying it wrote `data/TMC/variants_spec.json` and `variant_winners_grid.csv`.

- [ ] **Step 4: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(archetype_lab): move scripts/design_variants.py -> archetype_lab/cli/design_variants.py

CLI invocation: python -m archetype_lab.cli.design_variants --merchant TMC"
```

---

### Task 9: Move `scripts/make_variants.py` → `archetype_lab/cli/make_variants.py`

**Files:**
- Move: `scripts/make_variants.py` → `archetype_lab/cli/make_variants.py`
- Modify: imports + sys.path; route output through `shared.paths.variant_archetype_path`

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv scripts/make_variants.py archetype_lab/cli/make_variants.py
```

- [ ] **Step 2: Update path discovery + imports**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/make_variants.py`.

Update `REPO`:
```python
REPO = Path(__file__).resolve().parents[2]
```

Update imports:
```python
from shared.merchant_config import load_merchant_config
from shared.archetype_schema import Archetype
from shared.paths import variant_archetype_path
from archetype_lab.variants import make_variant
```

Replace the line that writes each variant's path. Find:
```python
out_path = cfg.variants_dir / f"{name}.json"
```
Replace with:
```python
out_path = variant_archetype_path(REPO, args.merchant, name)
out_path.parent.mkdir(parents=True, exist_ok=True)
```

Update the script's docstring `Usage:` line to:
```
    python -m archetype_lab.cli.make_variants --merchant TMC
```

- [ ] **Step 3: Smoke-test**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -m archetype_lab.cli.make_variants --merchant TMC --force 2>&1 | tail -10`
Expected: prints lines saying it wrote each variant JSON to `archetypes/tmc/variants/<name>.json`.

- [ ] **Step 4: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(archetype_lab): move scripts/make_variants.py -> archetype_lab/cli/make_variants.py

Writes variant archetypes through shared.paths.variant_archetype_path
to enforce the new archetypes/<merchant>/variants/<name>.json layout."
```

---

### Task 10: Move archetype_lab test files

**Files:**
- Move: `tests/test_fitting.py` → `archetype_lab/tests/test_fitting.py`
- Move: `tests/test_generator.py` → `archetype_lab/tests/test_generator.py`
- Move: `tests/test_variants.py` → `archetype_lab/tests/test_variants.py`
- Move: `tests/test_sanity.py` → `archetype_lab/tests/test_sanity.py`

(Test imports were already updated to `shared.archetype_schema` in Phase 1 Task 3. Plain `git mv` here.)

- [ ] **Step 1: Move all four files in one shot**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv tests/test_fitting.py archetype_lab/tests/test_fitting.py
git mv tests/test_generator.py archetype_lab/tests/test_generator.py
git mv tests/test_variants.py archetype_lab/tests/test_variants.py
git mv tests/test_sanity.py archetype_lab/tests/test_sanity.py
```

- [ ] **Step 2: Run the moved tests**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest archetype_lab/tests/ -v`
Expected: all four files' tests pass (the same ones that passed in `tests/` before the move).

- [ ] **Step 3: Run the FULL test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same count, all passing.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(archetype_lab): relocate fitting/generator/variants/sanity tests"
```

---

### Task 11: Update CLAUDE.md for Phase 2

**Files:**
- Modify: `CLAUDE.md` (Directory map + Module reference + Recipes sections)

- [ ] **Step 1: Update the directory map**

Open `/Users/amit/Desktop/MAB_V2/CLAUDE.md`. Find the `Directory map` section near the top. Update it to reflect:
- Add `shared/` and `archetype_lab/` directories.
- Note `simulator/` is now a re-export shim during transition (removed in Phase 3).
- Update `archetypes/` subtree to show the new per-merchant layout.

Example replacement (paste into the existing tree):

```
MAB_V2/
├── shared/                       schemas + cross-cutting (Phase 1)
│   ├── archetype_schema.py       Archetype dataclass (was simulator/archetype.py)
│   ├── merchant_config.py
│   ├── paths.py                  new-layout path helpers
│   └── tests/
├── archetype_lab/                Compartment 1 (Phase 2)
│   ├── fitting.py
│   ├── generator.py
│   ├── variants.py
│   ├── cli/                      fit.py, design_variants.py, make_variants.py
│   └── tests/                    test_fitting/generator/variants/sanity
├── simulator/                    transitional re-export shim (removed in Phase 3)
├── scripts/                      remaining scripts: run_baseline, run_variants,
│                                 compare_to_prod, compare_rule_to_baseline,
│                                 rule_performance, variant_comparison (move in Phase 3-4)
├── tests/                        conftest.py + remaining tests (move in Phase 3)
├── data/                         per-merchant inputs (unchanged)
├── archetypes/                   NEW layout
│   └── <merchant>/
│       ├── base.json
│       └── variants/<name>.json
├── runs/                         NEW layout (root-level dirs unchanged inside)
├── docs/
├── pyproject.toml                declares the four packages
├── pytest.ini
├── plan.md
└── CLAUDE.md
```

- [ ] **Step 2: Update the recipes for Phase 2 CLI invocations**

Find the `### Fit a merchant archetype` recipe and replace the command:
```
python scripts/fit_archetype.py --merchant TMC
```
with:
```
python -m archetype_lab.cli.fit --merchant TMC --name base
# optional: --prior-strength <float>  (default 0)
```

Find the `### Design + generate N variants of a merchant (gated)` recipe and replace the design + materialize commands:
```
python scripts/design_variants.py --merchant TMC
python scripts/make_variants.py --merchant TMC --force
```
with:
```
python -m archetype_lab.cli.design_variants --merchant TMC
python -m archetype_lab.cli.make_variants --merchant TMC --force
```

(Leave `run_baseline.py`, `compare_to_prod.py`, etc. untouched — they move in Phases 3–4.)

- [ ] **Step 3: Inspect**

Run: `cd /Users/amit/Desktop/MAB_V2 && grep -n "scripts/fit_archetype\|scripts/design_variants\|scripts/make_variants" CLAUDE.md`
Expected: no matches (all replaced with `python -m archetype_lab.cli.*`).

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add CLAUDE.md
git commit -m "docs: update CLAUDE.md for Phase 2 (shared/, archetype_lab/, new CLI invocations)"
```

---

### Task 12: Phase 2 verification gate

- [ ] **Step 1: Full test suite green**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~65 tests passing.

- [ ] **Step 2: Spot-check each new CLI**

Run all three smoke commands:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m archetype_lab.cli.fit --merchant TMC --name base 2>&1 | head -5
python -m archetype_lab.cli.design_variants --merchant TMC 2>&1 | head -5
python -m archetype_lab.cli.make_variants --merchant TMC --force 2>&1 | head -5
```

Expected: each prints success output without exception. `fit` writes `archetypes/tmc/base.json`. `make_variants` writes archetypes under `archetypes/tmc/variants/`.

- [ ] **Step 3: Verify the unmoved scripts still work**

Run a quick baseline against the freshly-fit archetype to confirm the shim chain is intact:
```bash
cd /Users/amit/Desktop/MAB_V2
python scripts/run_baseline.py --merchant TMC --max-days 3 --seed 42 --no-compare 2>&1 | tail -10
```

Expected: completes without exception; writes a run dir under `runs/tmc/base/baseline/<ts>/`. (If `--no-compare` isn't a flag, omit it.)

- [ ] **Step 4: Inspect commits**

Run: `cd /Users/amit/Desktop/MAB_V2 && git log --oneline origin/main..HEAD`
Expected: ~11 commits for Phase 2 work, plus the Phase 1 commits.

- [ ] **Step 5: Open the Phase 2 PR**

Create a PR titled `refactor: phase 2 — stand up archetype_lab/` with a body summarizing:
- Migration of on-disk archetypes to per-merchant subdir layout.
- Updated `MerchantConfig` path properties to new layout.
- Moved fitting / generator / variants source modules into `archetype_lab/`.
- Moved 3 CLIs into `archetype_lab/cli/` with `--name` support.
- Moved 4 test files.

Merge it before starting Phase 3.

---

## Phase 2 self-review checklist

- [ ] `archetype_lab/` contains `__init__.py`, `fitting.py`, `generator.py`, `variants.py`, `cli/{fit,design_variants,make_variants}.py`, `tests/{test_fitting,test_generator,test_variants,test_sanity}.py`.
- [ ] `simulator/` contains only `__init__.py` (the shim) + `runner.py` + `rules/` (those move in Phase 3).
- [ ] `scripts/` no longer contains `fit_archetype.py`, `design_variants.py`, or `make_variants.py`.
- [ ] `archetypes/tmc.json` is gone; `archetypes/tmc/base.json` exists.
- [ ] `archetypes/variants/` is gone; `archetypes/tmc/variants/` exists with all variant JSONs.
- [ ] `MerchantConfig.archetype_path` returns `archetypes/<merchant>/base.json`.
- [ ] All three new CLIs (`fit`, `design_variants`, `make_variants`) run from the repo root via `python -m archetype_lab.cli.<cmd>` and produce the expected outputs.
- [ ] `python scripts/run_baseline.py --merchant TMC ...` still works (uses the shim + updated `cfg.runs_dir`).
- [ ] CLAUDE.md updated with new directory map + new CLI invocations for archetype building.
- [ ] `pytest -q`: ~65 passing, 0 failing.

---

## What's still TODO after Phase 2

- `simulator/__init__.py` shim still exists (Phase 3 deletes the whole `simulator/` directory).
- `simulator/runner.py` and `simulator/rules/` still live in `simulator/` (Phase 3 moves them to `evaluation/`).
- `scripts/run_baseline.py`, `run_variants.py`, comparison scripts still in `scripts/` (Phases 3–4).
- No viz, no per-step cards (Phase 4).
- No `runs/index.csv` yet (Phase 4).

Proceed to `2026-05-12-mab-v2-phase3-evaluation.md` after this PR merges.
