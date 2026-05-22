# MAB_V2 Compartmentalization — Phase 3: `evaluation/`, delete `simulator/`

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the `evaluation/` package. Move runner + rules + their CLIs + their tests there. Rewrite the CLIs to accept `--archetype <name>` (resolves via `shared.paths`) so non-default archetypes work cleanly. Delete the `simulator/` directory entirely.

**Architecture:** Compartment-2 stands up. The auto-compare hook in `run_baseline.py` continues to import from `scripts.compare_to_prod` (unchanged — that script still lives at its old path); Phase 4 properly splits that script and reroutes the import. `simulator/` is deleted; any caller still using the shim breaks (we audit + fix in this phase).

**Prerequisite:** Phase 2 PR is merged.

**Verification gate:** `pytest -q` from repo root passes (~65 tests). `python -m evaluation.cli.run_baseline --merchant TMC --archetype base --max-days 3` produces a run dir under `runs/tmc/base/baseline/<ts>/` and writes `comparison_to_prod.md` (via the still-living `scripts/compare_to_prod.py`).

**Spec reference:** §2 (relevant rows), §4 Phase 3.

---

### Task 1: Scaffold `evaluation/` skeleton

**Files:**
- Create: `evaluation/__init__.py`
- Create: `evaluation/cli/__init__.py`
- Create: `evaluation/rules/__init__.py` *(placeholder; replaced in Task 2)*
- Create: `evaluation/tests/__init__.py`

- [ ] **Step 1: Create the package files**

Create `/Users/amit/Desktop/MAB_V2/evaluation/__init__.py` with:

```python
"""Compartment 2: run V1 (and V2 rules) day-by-day against an archetype.

Public API:
- run_simulation: drive the simulator + V1 day-by-day, optionally with a V2 rule
- ConvergenceRule, RULE_REGISTRY: base interface and registry for V2 rules

See CLAUDE.md for usage.
"""

# Re-exports enabled after Tasks 2–3 land:
# from .runner import run_simulation
# from .rules import RULE_REGISTRY
# from .rules.base import ConvergenceRule
```

Create `/Users/amit/Desktop/MAB_V2/evaluation/cli/__init__.py` and `/Users/amit/Desktop/MAB_V2/evaluation/tests/__init__.py` as empty files.

(Don't create `evaluation/rules/__init__.py` here — Task 2's `git mv` of `simulator/rules/` brings the existing one.)

- [ ] **Step 2: Verify**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "import evaluation; print(evaluation.__doc__.split(chr(10))[0])"`
Expected: `Compartment 2: run V1 (and V2 rules) day-by-day against an archetype.`

- [ ] **Step 3: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add evaluation/__init__.py evaluation/cli/__init__.py evaluation/tests/__init__.py
git commit -m "refactor: scaffold evaluation/ skeleton"
```

---

### Task 2: Move `simulator/rules/` to `evaluation/rules/`

**Files:**
- Move: `simulator/rules/` (whole directory) → `evaluation/rules/`
- Modify: `simulator/__init__.py` *(re-export updated in Task 4 once both runner + rules have moved)*

(Internal imports inside the rules subdirectory use `from .base import ...` style, which is package-relative; those keep working unchanged after the move.)

- [ ] **Step 1: Move the directory**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/rules evaluation/rules
```

- [ ] **Step 2: Verify the move**

Run: `ls /Users/amit/Desktop/MAB_V2/evaluation/rules/`
Expected: `__init__.py`, `base.py`, `hard_stop.py`, `long_tail_projection.py`, `traffic_convergence.py`.

Run: `ls /Users/amit/Desktop/MAB_V2/simulator/`
Expected: only `__init__.py` and `runner.py` remain (and possibly `__pycache__/`).

- [ ] **Step 3: Smoke-test the package imports**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "from evaluation.rules import RULE_REGISTRY; from evaluation.rules.base import ConvergenceRule; print(sorted(RULE_REGISTRY))"`
Expected: a list of rule names (something like `['hard_stop', 'long_tail_projection', 'traffic_convergence']`).

If any internal `from simulator.rules` import fails, find and fix it.

- [ ] **Step 4: Run the test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: tests in `tests/test_rules.py` will FAIL with import errors (`from simulator.rules import ...`). That's expected — we fix in Task 7.

If any OTHER tests fail (not just `test_rules`), that's a problem — investigate before continuing.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move simulator/rules/ -> evaluation/rules/

Tests in tests/test_rules.py temporarily fail due to import path; they are
relocated and their imports updated in a subsequent task this phase."
```

---

### Task 3: Move `simulator/runner.py` to `evaluation/runner.py`

**Files:**
- Move: `simulator/runner.py` → `evaluation/runner.py`
- Modify: imports inside the moved file

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv simulator/runner.py evaluation/runner.py
```

- [ ] **Step 2: Update the moved file's imports**

Open `/Users/amit/Desktop/MAB_V2/evaluation/runner.py`. Three import lines need updating:

1. The `sys.path.insert` line currently uses `parents[2]` (which was correct for `simulator/runner.py` — depth 2 from repo root to V1). Now that the file is at `evaluation/runner.py` (same depth from repo root), `parents[2]` still works. **Verify** this resolves correctly:

```python
sys.path.insert(0, str((Path(__file__).resolve().parents[2] / "MAB_prod")))
```

`parents[2]` from `MAB_V2/evaluation/runner.py` → `parents[0]=evaluation`, `parents[1]=MAB_V2`, `parents[2]=parent-of-MAB_V2`. Same as before. Leave it.

2. Replace `from .generator import SimulatorGenerator` with `from archetype_lab.generator import SimulatorGenerator`.

3. Replace `from .rules.base import ConvergenceRule` with `from evaluation.rules.base import ConvergenceRule`.

(The `from shared.archetype_schema import Archetype` line was already fixed in Phase 1. Verify it's there.)

- [ ] **Step 3: Verify the runner imports cleanly**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "from evaluation.runner import run_simulation; print('ok')"`
Expected: `ok`.

- [ ] **Step 4: Run the test suite (expect partial failure)**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: `tests/test_runner.py` and `tests/test_rules.py` fail (import errors). All other tests pass.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: move simulator/runner.py -> evaluation/runner.py

Internal imports rerouted to archetype_lab.generator and evaluation.rules.base.
test_runner.py and test_rules.py still fail import; relocated in a later task."
```

---

### Task 4: Enable `evaluation/__init__.py` re-exports + delete `simulator/`

**Files:**
- Modify: `evaluation/__init__.py` (uncomment re-exports)
- Delete: `simulator/__init__.py` + entire `simulator/` directory

**Why:** With runner and rules now in `evaluation/`, `simulator/` contains only the shim — and there's nothing left for it to re-export from itself. Time to remove. Any caller still using `from simulator import ...` will fail — we audit them next.

- [ ] **Step 1: Enable evaluation re-exports**

Open `/Users/amit/Desktop/MAB_V2/evaluation/__init__.py`. Replace contents with:

```python
"""Compartment 2: run V1 (and V2 rules) day-by-day against an archetype.

Public API:
- run_simulation: drive the simulator + V1 day-by-day, optionally with a V2 rule
- ConvergenceRule, RULE_REGISTRY: base interface and registry for V2 rules

See CLAUDE.md for usage.
"""

from .runner import run_simulation
from .rules import RULE_REGISTRY
from .rules.base import ConvergenceRule

__all__ = ["run_simulation", "RULE_REGISTRY", "ConvergenceRule"]
```

- [ ] **Step 2: Audit remaining `simulator` imports**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
grep -rn "^from simulator\|^import simulator" --include="*.py" .
```

Expected matches:
- `scripts/run_baseline.py`, `scripts/run_variants.py`, `scripts/compare_to_prod.py`, `scripts/compare_rule_to_baseline.py`, `scripts/rule_performance.py`, `scripts/variant_comparison.py` (all script files that haven't moved yet)
- `tests/test_runner.py`, `tests/test_rules.py` (already broken — being moved in Task 7)

If any test file (other than test_runner / test_rules) still references `simulator`, fix it in this step.

- [ ] **Step 3: Update remaining `scripts/*.py` to use new compartments**

The scripts in `scripts/` (the ones that move in Phase 4) currently import via the shim. Patch them now so they survive `simulator/` deletion:

For each of:
- `scripts/run_baseline.py`
- `scripts/run_variants.py`
- `scripts/compare_to_prod.py`
- `scripts/compare_rule_to_baseline.py`
- `scripts/rule_performance.py`
- `scripts/variant_comparison.py`

Replace the imports:

| Old | New |
|---|---|
| `from simulator import load_merchant_config` | `from shared.merchant_config import load_merchant_config` |
| `from simulator.archetype import Archetype` (etc.) | `from shared.archetype_schema import Archetype` (etc.) — already done in Phase 1, but verify |
| `from simulator.runner import run_simulation` | `from evaluation.runner import run_simulation` |
| `from simulator.rules import RULE_REGISTRY, ConvergenceRule` | `from evaluation.rules import RULE_REGISTRY, ConvergenceRule` |
| `from simulator.rules.base import ...` | `from evaluation.rules.base import ...` |
| `from simulator.variants import make_variant` (if any) | `from archetype_lab.variants import make_variant` |
| `from simulator.fitting import fit_archetype` (if any) | `from archetype_lab.fitting import fit_archetype` |

(`run_baseline.py:37` already imports `from scripts.compare_to_prod import compare_run_to_prod` — leave that.)

After patching, run:
```bash
cd /Users/amit/Desktop/MAB_V2
grep -rn "^from simulator\|^import simulator" --include="*.py" scripts/
```
Expected: no matches.

- [ ] **Step 4: Delete `simulator/` directory**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git rm -r simulator/
```

- [ ] **Step 5: Verify everything still imports**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -c "from evaluation import run_simulation, RULE_REGISTRY, ConvergenceRule; from archetype_lab import fit_archetype, make_variant, SimulatorGenerator; from shared.archetype_schema import Archetype; print('ok')"
```
Expected: `ok`.

- [ ] **Step 6: Run the test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: `test_runner.py` and `test_rules.py` still fail (their imports point at simulator, which no longer exists). All other tests pass.

- [ ] **Step 7: Run a smoke command through the scripts (still living in scripts/)**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python scripts/run_baseline.py --merchant TMC --max-days 3 --seed 42 --no-compare 2>&1 | tail -10
```
Expected: completes without exception; writes to `runs/tmc/base/baseline/<ts>/`.

- [ ] **Step 8: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: delete simulator/ entirely; scripts reroute through evaluation/

evaluation/__init__.py re-exports run_simulation, RULE_REGISTRY,
ConvergenceRule. Scripts/ files have their simulator.* imports updated
to source from shared/, archetype_lab/, evaluation/ directly. The shim
is no longer needed."
```

---

### Task 5: Move + rewrite `scripts/run_baseline.py` → `evaluation/cli/run_baseline.py`

**Files:**
- Move + rewrite: `scripts/run_baseline.py` → `evaluation/cli/run_baseline.py`

**Why:** New `--archetype <name>` flag (string, default `"base"`) — resolves via `shared.paths`. Run dir computed via `shared.paths.run_dir(..., kind="baseline", ts=...)`. Auto-compare hook continues to call `scripts.compare_to_prod:compare_run_to_prod`; Phase 4 splits that script and updates the import.

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv scripts/run_baseline.py evaluation/cli/run_baseline.py
```

- [ ] **Step 2: Update `REPO` and the argument parser**

Open `/Users/amit/Desktop/MAB_V2/evaluation/cli/run_baseline.py`.

Update `REPO`:
```python
REPO = Path(__file__).resolve().parents[2]
```

Find the existing `--archetype` argument and replace it with:
```python
    parser.add_argument(
        "--archetype",
        type=str,
        default="base",
        help=(
            "Archetype name. Resolved to archetypes/<merchant>/<name>.json. "
            "Variants use 'variants/<name>'. Default: 'base'."
        ),
    )
```

- [ ] **Step 3: Replace archetype-path resolution and run-dir construction**

Find the block that resolves `archetype_path` (around line 141 today):
```python
archetype_path = args.archetype if args.archetype is not None else cfg.archetype_path
```

Replace with:
```python
from shared.paths import archetype_path as _archetype_path
from shared.paths import variant_archetype_path as _variant_archetype_path
from shared.paths import run_dir as _run_dir

if args.archetype.startswith("variants/"):
    archetype_path = _variant_archetype_path(REPO, args.merchant, args.archetype[len("variants/"):])
else:
    archetype_path = _archetype_path(REPO, args.merchant, args.archetype)
```

(Place the three `from shared.paths import ...` lines at the top of the file with the other imports; they're shown inline here for clarity but should be moved up.)

Find the run_dir construction (around line 163):
```python
run_dir = cfg.runs_dir / ts
```

Replace with:
```python
run_dir = _run_dir(REPO, args.merchant, archetype=args.archetype, kind="baseline", ts=ts)
```

- [ ] **Step 4: Update the missing-archetype error message**

Find the error block (around line 156-160):
```python
if not archetype_path.exists():
    raise SystemExit(
        f"missing archetype {archetype_path}. "
        f"Run: python scripts/fit_archetype.py --merchant {args.merchant}"
    )
```

Replace with:
```python
if not archetype_path.exists():
    raise SystemExit(
        f"missing archetype {archetype_path}. "
        f"Run: python -m archetype_lab.cli.fit --merchant {args.merchant} --name {args.archetype}"
    )
```

- [ ] **Step 5: Update the file's module docstring**

Update the `Usage:` section in the docstring at the top of the file:
```
Usage:
    python -m evaluation.cli.run_baseline --merchant TMC --archetype base
    python -m evaluation.cli.run_baseline --merchant TMC --archetype variants/anti_baseline
```

- [ ] **Step 6: Smoke-test**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m evaluation.cli.run_baseline --merchant TMC --archetype base --max-days 3 --seed 42 2>&1 | tail -10
```
Expected: completes; writes a run dir at `runs/tmc/base/baseline/<ts>/`. Auto-compare runs (via `scripts.compare_to_prod`) and writes `comparison_to_prod.md` in the run dir.

- [ ] **Step 7: Run the full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: same set of failures (`test_runner`, `test_rules` still pending Task 7); everything else passing.

- [ ] **Step 8: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(evaluation): move scripts/run_baseline.py -> evaluation/cli/run_baseline.py

--archetype is now a name (default 'base'); paths resolve via shared.paths.
Output dir is runs/<merchant>/<archetype>/baseline/<ts>/.
Auto-compare hook still imports from scripts.compare_to_prod; Phase 4 splits
that script and reroutes the import."
```

---

### Task 6: Move + rewrite `scripts/run_variants.py` → `evaluation/cli/run_rule.py`

**Files:**
- Move + rewrite: `scripts/run_variants.py` → `evaluation/cli/run_rule.py`

**Why:** This is the "V1 + V2 rule" command — the name now reflects what it does. `--archetype <name>` accepts `base` or `variants/<name>`. `--rule <name>` selects the V2 rule from `RULE_REGISTRY`. Run dir built from `shared.paths.run_dir(..., kind=rule_name or "baseline", ts=...)`.

- [ ] **Step 1: Move the file**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv scripts/run_variants.py evaluation/cli/run_rule.py
```

- [ ] **Step 2: Update path discovery + imports**

Open `/Users/amit/Desktop/MAB_V2/evaluation/cli/run_rule.py`.

Update `REPO`:
```python
REPO = Path(__file__).resolve().parents[2]
```

Update imports to use `shared.paths` and `evaluation.runner` / `.rules`:
```python
from shared.merchant_config import load_merchant_config
from shared.archetype_schema import Archetype
from shared.paths import archetype_path as _archetype_path, variant_archetype_path as _variant_archetype_path, run_dir as _run_dir
from evaluation.runner import run_simulation
from evaluation.rules import RULE_REGISTRY, ConvergenceRule
```

- [ ] **Step 3: Add `--archetype` and (re-confirm) `--rule` flags**

Find the argument parser. Replace the existing variant-targeting flag (likely something like `--variant`) with:
```python
    parser.add_argument(
        "--archetype",
        type=str,
        required=True,
        help=(
            "Archetype name. 'base' for the base archetype, 'variants/<name>' "
            "for a variant. Resolved via shared.paths."
        ),
    )
    parser.add_argument(
        "--rule",
        type=str,
        required=True,
        choices=sorted(RULE_REGISTRY.keys()),
        help="V2 convergence rule to apply.",
    )
```

(Remove any `--all-variants` looping behavior — `run_rule` runs one (archetype, rule) pair per invocation. If the user wants a sweep, that's a thin shell loop.)

- [ ] **Step 4: Replace per-variant run-dir logic with `shared.paths.run_dir`**

Find the run-dir construction (around lines 168-173 today):
```python
if rule_name is None:
    run_dir = cfg.variant_runs_dir / variant_name / ts
else:
    run_dir = cfg.variant_runs_dir / variant_name / rule_name / ts
```

The new logic uses `shared.paths.run_dir`. Replace with a function that takes the resolved archetype name (string) + rule name + ts:

```python
def _resolve_archetype_path(merchant: str, archetype: str) -> Path:
    if archetype.startswith("variants/"):
        return _variant_archetype_path(REPO, merchant, archetype[len("variants/"):])
    return _archetype_path(REPO, merchant, archetype)


def _build_run_dir(merchant: str, archetype: str, rule_name: str, ts: str) -> Path:
    return _run_dir(REPO, merchant, archetype=archetype, kind=rule_name, ts=ts)
```

In `main()`:
```python
arch_path = _resolve_archetype_path(args.merchant, args.archetype)
if not arch_path.exists():
    raise SystemExit(
        f"missing archetype {arch_path}. "
        f"Hint: run `python -m archetype_lab.cli.make_variants --merchant {args.merchant}` "
        f"or `python -m archetype_lab.cli.fit --merchant {args.merchant} --name {args.archetype}`"
    )

ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
run_dir = _build_run_dir(args.merchant, args.archetype, args.rule, ts)
run_dir.mkdir(parents=True, exist_ok=True)
```

Drop any code that loops over multiple variants — `run_rule` is single-shot. (Remove `_run_one_variant` if it's a helper that wraps the multi-loop.)

- [ ] **Step 5: Build the rule instance from CLI args**

The current `_build_rule` helper takes a rule name + `cfg`. It stays mostly the same, but called once with `args.rule` instead of being looped. Inline it if there's only one call site now:

```python
rule = _build_rule(args.rule, cfg)
result = run_simulation(
    archetype=Archetype.from_json(arch_path),
    max_days=args.max_days,
    seed=args.seed,
    spg_path=cfg.spg_csv,
    optimizing_threshold=cfg.v1.optimizing_threshold,
    sufficing_threshold=cfg.v1.sufficing_threshold,
    control_population_percentage=cfg.v1.control_population_percentage,
    min_orders_for_convergence=cfg.v1.min_orders_for_convergence,
    optimizing_metric=cfg.v1.optimizing_metric,
    sufficing_metric=cfg.v1.sufficing_metric,
    rule=rule,
)
```

(Preserve whatever output-writing the current `_run_one_variant` does. Just inline it into `main()` since there's only one run per invocation now.)

- [ ] **Step 6: Update the module docstring**

```
Usage:
    python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection
    python -m evaluation.cli.run_rule --merchant TMC --archetype variants/anti_baseline --rule hard_stop
```

- [ ] **Step 7: Smoke-test**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection --max-days 3 --seed 42 2>&1 | tail -10
```
Expected: completes; writes a run dir at `runs/tmc/base/long_tail_projection/<ts>/`.

Run another against a variant:
```bash
python -m evaluation.cli.run_rule --merchant TMC --archetype variants/baseline_projected --rule long_tail_projection --max-days 3 --seed 42 2>&1 | tail -10
```
Expected: writes to `runs/tmc/variants/baseline_projected/long_tail_projection/<ts>/`.

- [ ] **Step 8: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor(evaluation): move scripts/run_variants.py -> evaluation/cli/run_rule.py

Single-shot 'V1 + V2 rule' command. --archetype <name> (incl. 'variants/<n>')
and --rule <registered-name>. Output: runs/<merchant>/<archetype>/<rule>/<ts>/.
Resolved via shared.paths.{archetype_path,variant_archetype_path,run_dir}."
```

---

### Task 7: Move `tests/test_runner.py` and `tests/test_rules.py` to `evaluation/tests/`

**Files:**
- Move: `tests/test_runner.py` → `evaluation/tests/test_runner.py`
- Move: `tests/test_rules.py` → `evaluation/tests/test_rules.py`
- Modify: import paths inside both files

- [ ] **Step 1: Move the files**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git mv tests/test_runner.py evaluation/tests/test_runner.py
git mv tests/test_rules.py evaluation/tests/test_rules.py
```

- [ ] **Step 2: Update imports in `evaluation/tests/test_runner.py`**

Open `/Users/amit/Desktop/MAB_V2/evaluation/tests/test_runner.py`. Replace:

```python
from simulator.fitting import fit_archetype
from simulator.runner import run_simulation
```

with:
```python
from archetype_lab.fitting import fit_archetype
from evaluation.runner import run_simulation
```

- [ ] **Step 3: Update imports in `evaluation/tests/test_rules.py`**

Open `/Users/amit/Desktop/MAB_V2/evaluation/tests/test_rules.py`. Replace:

```python
from simulator.rules import (
```
with:
```python
from evaluation.rules import (
```

And replace:
```python
from simulator.rules.base import (
```
with:
```python
from evaluation.rules.base import (
```

(The `from simulator.archetype import (` should already say `from shared.archetype_schema import (` from Phase 1 Task 3. If it doesn't, fix it now.)

- [ ] **Step 4: Run the moved tests**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/ -v`
Expected: all tests in `test_runner.py` and `test_rules.py` PASS.

- [ ] **Step 5: Run the FULL test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~65 tests passing (the original count, all green again).

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "test(evaluation): relocate test_runner.py + test_rules.py with updated imports"
```

---

### Task 8: Update CLAUDE.md for Phase 3

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Update the directory map**

Open `/Users/amit/Desktop/MAB_V2/CLAUDE.md`. Update the directory map to:
- Remove `simulator/`.
- Add `evaluation/` with its subdirs.
- Note that `scripts/` still has the comparison scripts (move in Phase 4).

Replacement tree section:

```
MAB_V2/
├── shared/                       schemas + cross-cutting (Phase 1)
├── archetype_lab/                Compartment 1 (Phase 2)
├── evaluation/                   Compartment 2 (Phase 3)
│   ├── runner.py
│   ├── rules/                    base, hard_stop, long_tail_projection, traffic_convergence
│   ├── cli/                      run_baseline.py, run_rule.py
│   └── tests/                    test_runner, test_rules
├── scripts/                      remaining: compare_to_prod.py, compare_rule_to_baseline.py,
│                                 rule_performance.py, variant_comparison.py (move in Phase 4)
├── tests/                        conftest.py + (Phase 4 adds test_smoke.py)
├── data/, archetypes/, runs/, docs/, pyproject.toml, pytest.ini, plan.md, CLAUDE.md
```

- [ ] **Step 2: Update the recipes**

Find the `### Run a baseline simulation against V1` recipe and replace the command:
```
python scripts/run_baseline.py --merchant TMC
```
with:
```
python -m evaluation.cli.run_baseline --merchant TMC --archetype base
# optional: --archetype variants/<name>, --max-days, --seed,
#           --optimizing-threshold, --sufficing-threshold, --start-date, --no-compare
```

Find the `### Run a variant through V1` recipe and replace:
```
python scripts/run_variants.py --merchant TMC
```
with:
```
python -m evaluation.cli.run_rule --merchant TMC --archetype <name|variants/name> --rule <rule>
# Example: python -m evaluation.cli.run_rule --merchant TMC --archetype variants/baseline_projected --rule long_tail_projection
```

Add a note that the auto-compare hook in `run_baseline` currently still invokes `scripts/compare_to_prod.py` — Phase 4 splits that script and reroutes through `evaluation/scoring.py` + `viz/`.

- [ ] **Step 3: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add CLAUDE.md
git commit -m "docs: update CLAUDE.md for Phase 3 (evaluation/, simulator/ deleted)"
```

---

### Task 9: Phase 3 verification gate

- [ ] **Step 1: Full test suite green**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~65 tests passing.

- [ ] **Step 2: Smoke-test all CLIs**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m archetype_lab.cli.fit --merchant TMC --name base 2>&1 | head -3
python -m evaluation.cli.run_baseline --merchant TMC --archetype base --max-days 3 2>&1 | tail -5
python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection --max-days 3 2>&1 | tail -5
python -m evaluation.cli.run_rule --merchant TMC --archetype variants/baseline_projected --rule long_tail_projection --max-days 3 2>&1 | tail -5
```

Expected: each completes successfully. Output directories created at:
- `archetypes/tmc/base.json`
- `runs/tmc/base/baseline/<ts>/`
- `runs/tmc/base/long_tail_projection/<ts>/`
- `runs/tmc/variants/baseline_projected/long_tail_projection/<ts>/`

- [ ] **Step 3: Verify `simulator/` is gone**

Run:
```bash
test ! -d /Users/amit/Desktop/MAB_V2/simulator && echo "simulator/ removed" || echo "PROBLEM"
```
Expected: `simulator/ removed`.

- [ ] **Step 4: Verify no leftover `from simulator` imports**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
grep -rn "^from simulator\|^import simulator" --include="*.py" . 2>&1 | grep -v __pycache__ || echo "clean"
```
Expected: `clean`.

- [ ] **Step 5: Open the Phase 3 PR**

Title: `refactor: phase 3 — stand up evaluation/, delete simulator/`

Body summarizes:
- Moved runner + rules into `evaluation/`.
- New CLIs at `evaluation/cli/run_baseline.py` + `evaluation/cli/run_rule.py`, with `--archetype <name>` and `--rule <name>` flags resolved through `shared.paths`.
- Deleted `simulator/` entirely.
- Auto-compare hook still routes through `scripts.compare_to_prod` pending Phase 4 split.

Merge before starting Phase 4.

---

## Phase 3 self-review checklist

- [ ] `simulator/` directory no longer exists.
- [ ] `evaluation/` contains `__init__.py`, `runner.py`, `rules/`, `cli/{run_baseline,run_rule}.py`, `tests/{test_runner,test_rules}.py`.
- [ ] `scripts/` contains only `compare_to_prod.py`, `compare_rule_to_baseline.py`, `rule_performance.py`, `variant_comparison.py`, and `__init__.py`. No `fit_archetype.py`, `run_baseline.py`, `run_variants.py`, etc.
- [ ] No file (other than `__pycache__` artifacts) does `from simulator` or `import simulator`.
- [ ] `python -m evaluation.cli.run_baseline --merchant TMC --archetype base` produces `runs/tmc/base/baseline/<ts>/` and `comparison_to_prod.md`.
- [ ] `python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection` produces `runs/tmc/base/long_tail_projection/<ts>/`.
- [ ] `python -m evaluation.cli.run_rule --merchant TMC --archetype variants/<name> --rule <rule>` produces `runs/tmc/variants/<name>/<rule>/<ts>/`.
- [ ] CLAUDE.md updated with new directory map + new CLI invocations for `run_baseline` and `run_rule`.
- [ ] `pytest -q`: ~65 passing, 0 failing.

---

## What's still TODO after Phase 3

- `scripts/compare_to_prod.py`, `compare_rule_to_baseline.py`, `rule_performance.py`, `variant_comparison.py` still live in `scripts/`.
- No viz cards (Phase 4).
- No `evaluation/scoring.py` proper module (Phase 4 splits the comparison scripts into scoring + viz).
- No `runs/index.csv` (Phase 4).
- No `archetype_card.html`, `simulation_card.html`, `rule_eval_card.html` (Phase 4).
- The auto-compare hook in `evaluation/cli/run_baseline.py` still imports `from scripts.compare_to_prod import compare_run_to_prod` — Phase 4 reroutes.

Proceed to `2026-05-12-mab-v2-phase4-viz.md` after this PR merges.
