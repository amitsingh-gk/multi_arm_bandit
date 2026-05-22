# MAB_V2 Compartmentalization — Design Spec

- **Date:** 2026-05-12
- **Status:** Design approved; pending implementation plan
- **Author:** brainstorming session (Claude + Amit)
- **Successor to:** `2026-05-01-tmc-archetype-synthetic-data-design.md`

## Context

Today the MAB_V2 repo grew organically. All code lives in a flat `simulator/` package (archetype fitting, generator, runner, merchant config) with a recent `simulator/rules/` subpackage for V2 convergence rules. CLI scripts are pooled in `scripts/`, where some files mix evaluation math with markdown rendering (e.g., `compare_to_prod.py` is 438 LoC of comparison + table emission). Tests are pooled in `tests/`. The "visualization" surface today is a handful of markdown/CSV emitters and a separate interactive HTML report skill at `~/.claude/skills/mab-report/` that lives outside this repo.

The next phase of work (per `plan.md`) is V2 convergence rules + Bayesian methods evaluated against the V1 baseline. The eventual aim is to "explode the experimentation space" — many merchants × many archetypes × many variants × many rules × many runs — and to be able to validate each step of any single experiment "at a cursory look" without manually crunching numbers.

The current structure has three problems for that direction:
1. **Mixed concerns.** Scripts like `compare_to_prod.py` and `compare_rule_to_baseline.py` interleave numerical computation with rendering. Hard to extend either without touching the other.
2. **No per-step diagnostic viz.** There's no canonical artifact you open to validate that an archetype was fit correctly, or that a sim run looks sensible, or that a rule did what it should — you read CSVs.
3. **No structural separation** between (a) building the inputs to experimentation (archetypes, synthetic data), (b) running and evaluating different convergence techniques against those inputs, and (c) visualizing what happened.

This spec defines a compartmentalized layout that fixes those three problems and prepares the repo for the experimentation explosion.

## Goals

- **Swappable plug-ins.** Slot in a new convergence rule, a new fitting method, or a new card format without touching the others.
- **Cleaner mental model.** The three responsibilities (build inputs, run + evaluate, visualize) become three top-level packages with one-way dependencies.
- **Prep for splitting repos later.** Boundaries strict enough that a future per-compartment split is mechanical, not painful.
- **Per-step diagnostic viz.** Every step (archetype fit, simulation run, rule-eval run) emits a clearly-named HTML "card" alongside its data. Open the card, eyeball the PASS/AMBER/FAIL banner + key charts, validate the step without reading raw numbers.
- **Storage scales cleanly.** Multiple archetypes per merchant, multiple sims per archetype, multiple rules per archetype × variant — all browsable in a uniform directory tree, plus a flat `runs/index.csv` catalog for cross-run exploration.

## Non-goals

- **V2 rule development is paused during the refactor.** No new rules land in this work.
- **V1 (`../MAB_prod/`) stays read-only.** Untouched.
- **Archetype JSON schema is unchanged** (the only addition is a `schema_version` field). Merchant `data/<merchant>/config.json` schema is unchanged.
- **The interactive HTML-report skill (`~/.claude/skills/mab-report/`) is NOT pulled into this repo.** The repo's viz compartment is the per-step diagnostic cards. The cross-run interactive browser is deferred (Phase-4+ ambition; not in scope for this refactor).
- **No retroactive migration of pre-refactor `runs/<merchant>/<ts>/` dirs.** Old runs keep working with old viz; new runs use the new layout. (Optional one-time `mv` is documented but not part of the default migration.)
- **No new V1 prod-config parity changes.** TMC's thresholds, metric names, etc. stay as recorded in `data/TMC/config.json`.

## Architecture — Approach 1 (sibling packages + `shared/`)

```
MAB_V2/
├── shared/                         schemas + cross-cutting (Archetype dataclass, MerchantConfig, paths)
├── archetype_lab/                  Compartment 1: fit, generate synthetic data, variants
├── evaluation/                     Compartment 2: run V1 / V2 rules, score
├── viz/                            Compartment 3: per-step HTML diagnostic cards
├── data/                           per-merchant raw inputs (unchanged)
├── archetypes/                     fitted archetypes (deeper layout — see §3)
├── runs/                           per-run outputs + runs/index.csv (deeper layout)
├── docs/
├── tests/                          top-level: conftest.py + test_smoke.py only
├── pyproject.toml
├── pytest.ini
├── plan.md
└── CLAUDE.md
```

Each compartment has its own `cli/` and `tests/` subdir.

### Dependency graph (one-way; enforced via code review)

```
shared/  ←──  archetype_lab/  ←──  evaluation/
   ↑                ↑                  ↑
   └────────────────┴──────────────────┴────── viz/
```

- `shared/` imports nothing from compartments.
- `archetype_lab/` imports from `shared/` only.
- `evaluation/` imports from `shared/` and `archetype_lab/` (needs `Archetype` dataclass + `SimulatorGenerator` to drive day-by-day).
- `viz/` imports from `shared/` only. **`viz` does not import from `archetype_lab` or `evaluation`** — it consumes only file artifacts (JSONs + CSVs in the schemas defined in `shared/run_schema.py`).

The `viz` constraint is what keeps the cards portable and the viz compartment splittable. Viz reads `run_dir/scoring.json` + the archetype JSON; it doesn't care which compartment produced them.

## §1 Interface contracts

### What each compartment publishes

**`archetype_lab/`:**
- `archetypes/<merchant>/<name>.json` — `Archetype` JSON (existing schema + new `schema_version`).
- `archetypes/<merchant>/variants/<name>.json` — variant archetypes.
- `data/<merchant>/variants_spec.json`, `data/<merchant>/variant_winners_grid.csv` — variant design artifacts.
- **Python API:** `fit_archetype(...)`, `make_variant(...)`, `SimulatorGenerator(archetype, rng).step(state)`.

**`evaluation/`:**
- `runs/<merchant>/<archetype>/baseline/<ts>/` — V1 baseline run dir. Files: `day_on_day.csv`, `daily_summary.csv`, `final_grid.csv`, `meta.json`, `scoring.json`, `mab_optimizer.log`.
- `runs/<merchant>/<archetype>/<rule>/<ts>/` — V2 rule-eval run dir. Files: `per_cell_outcomes.csv`, `daily_summary.csv`, `meta.json`, `rule_score.json`, `mab_optimizer.log`.
- `runs/<merchant>/variants/<variant>/...` — runs against a variant archetype, mirroring the above tree under the per-merchant `variants/` subdir.
- `runs/index.csv` — flat catalog of every run.
- **Python API:** `run_simulation(archetype, ..., rule=None)`, `score_vs_prod(run_dir, prod_csv)`, `score_vs_baseline(rule_run, baseline_run)`, `score_vs_truth(rule_run, variant_archetype)`.

**`viz/`:**
- `archetypes/<merchant>/<name>.archetype_card.html` — diagnostic card next to its JSON.
- `runs/<merchant>/<archetype>/baseline/<ts>/simulation_card.html` — card inside each baseline run dir.
- `runs/<merchant>/<archetype>/<rule>/<ts>/rule_eval_card.html` — card inside each rule-eval run dir.
- `runs/<merchant>/variant_comparison_<rule>_<ts>.html` — cross-variant comparison card (multi-run aggregate).
- **Python API:** `render_archetype_card(archetype_path) -> Path`, `render_simulation_card(run_dir) -> Path`, `render_rule_eval_card(rule_run_dir) -> Path`, `render_variant_comparison_card(merchant, rule) -> Path`.

### What lives in `shared/`

Minimal — only what crosses compartment boundaries.

- `archetype_schema.py` — `Archetype`, `NormalParams`, `SignalActionTruth`, `ActionTruth` dataclasses + `to_json` / `from_json`. (Migrated from `simulator/archetype.py`.)
- `run_schema.py` *(new)* — dataclasses + validators for `scoring.json`, `rule_score.json`, `meta.json`. Includes `schema_version` on every artifact.
- `merchant_config.py` — unchanged.
- `paths.py` *(new)* — path conventions: `archetype_path(merchant, name)`, `run_dir(merchant, archetype, rule_or_baseline, ts)`, etc.

Cells (`(S1, S2, S3)` tuples) and the 5 arms are stable constants — also live in `shared/`.

### Card naming convention

Each diagnostic card is named `<step>_card.html` — never just `report.html` — so the step is unambiguous when you open a folder.

- `archetype_card.html` — generated when an archetype is fit or made.
- `simulation_card.html` — generated alongside a baseline sim run.
- `rule_eval_card.html` — generated alongside a V2 rule-eval run.
- `variant_comparison_card_<rule>_<ts>.html` — cross-variant comparison for one rule.

Each card has a top banner identifying step + merchant + archetype + (if applicable) rule + timestamp.

## §2 File mapping (source → destination)

### Moves (rename + relocate, contents largely unchanged)

| Source | Destination | Notes |
|---|---|---|
| `simulator/archetype.py` | `shared/archetype_schema.py` | Pure schema. |
| `simulator/merchant_config.py` | `shared/merchant_config.py` | Unchanged. |
| `simulator/fitting.py` | `archetype_lab/fitting.py` | Import path update. |
| `simulator/generator.py` | `archetype_lab/generator.py` | Import path update. |
| `simulator/variants.py` | `archetype_lab/variants.py` | Import path update. |
| `simulator/runner.py` | `evaluation/runner.py` | Import path update; extract auto-compare hook into a separate function. |
| `simulator/rules/base.py` | `evaluation/rules/base.py` | — |
| `simulator/rules/hard_stop.py` | `evaluation/rules/hard_stop.py` | — |
| `simulator/rules/long_tail_projection.py` | `evaluation/rules/long_tail_projection.py` | — |
| `simulator/rules/traffic_convergence.py` | `evaluation/rules/traffic_convergence.py` | — |
| `simulator/rules/__init__.py` | `evaluation/rules/__init__.py` | — |
| `scripts/fit_archetype.py` | `archetype_lab/cli/fit.py` | New invocation: `python -m archetype_lab.cli.fit`. |
| `scripts/design_variants.py` | `archetype_lab/cli/design_variants.py` | — |
| `scripts/make_variants.py` | `archetype_lab/cli/make_variants.py` | — |
| `scripts/run_baseline.py` | `evaluation/cli/run_baseline.py` | V1 baseline against any archetype; `--archetype <name>` accepts `base` or `variants/<name>`. Calls scoring + viz at the end. |
| `scripts/run_variants.py` | `evaluation/cli/run_rule.py` | Renamed — this is the "V1 + V2 rule" command. Also accepts any `--archetype <name>`; `--rule <name>` selects the rule. Calls scoring + viz at the end. |
| `tests/conftest.py` | `tests/conftest.py` | Stays top-level. |
| `tests/test_smoke.py` | `tests/test_smoke.py` | True cross-compartment smoke. |
| `tests/test_archetype.py` | `shared/tests/test_archetype_schema.py` | Tests the dataclass. |
| `tests/test_fitting.py` | `archetype_lab/tests/test_fitting.py` | — |
| `tests/test_generator.py` | `archetype_lab/tests/test_generator.py` | — |
| `tests/test_variants.py` | `archetype_lab/tests/test_variants.py` | — |
| `tests/test_sanity.py` | `archetype_lab/tests/test_sanity.py` | — |
| `tests/test_runner.py` | `evaluation/tests/test_runner.py` | — |
| `tests/test_rules.py` | `evaluation/tests/test_rules.py` | — |

### Splits (one file → multiple; scoring math vs rendering separated)

| Source | Split into | What each takes |
|---|---|---|
| `scripts/compare_to_prod.py` (438 LoC) | `evaluation/scoring.py` (~200 LoC) | Deltas, decision-parity computation, `scoring.json` writer. |
|  | `viz/simulation_card.py` (~250 LoC) | Reads run dir + `scoring.json` + archetype → renders card. Replaces `comparison_to_prod.md`. |
|  | `viz/cli/simulation_card.py` | Thin CLI wrapper. |
| `scripts/compare_rule_to_baseline.py` (537 LoC) | `evaluation/scoring.py` (~250 LoC additional) | `score_vs_baseline` math, `rule_score.json` writer. |
|  | `viz/rule_eval_card.py` (~300 LoC) | Renders rule-eval card; reads ground truth from variant archetype when present. |
|  | `viz/cli/rule_eval_card.py` | CLI wrapper. |
| `scripts/rule_performance.py` (189 LoC) | `viz/components/rule_charts.py` | Chart helpers used by rule-eval card. |
| `scripts/variant_comparison.py` (246 LoC) | `evaluation/scoring.py` (~80 LoC) + `viz/variant_comparison_card.py` + `viz/cli/variant_comparison_card.py` | Cross-variant comparison math + cross-run card. |

### New files (don't exist today)

- `shared/__init__.py`
- `shared/run_schema.py`
- `shared/paths.py`
- `shared/tests/test_run_schema.py`
- `archetype_lab/__init__.py`, `archetype_lab/cli/__init__.py`
- `evaluation/__init__.py`, `evaluation/cli/__init__.py`
- `evaluation/scoring.py`
- `evaluation/cli/score.py` — standalone scoring command (idempotent rescore of an existing run dir).
- `evaluation/cli/rebuild_index.py` — one-time backfill that walks `runs/` and reconstructs `runs/index.csv`.
- `viz/__init__.py`
- `viz/archetype_card.py` *(genuinely new — no equivalent today)*
- `viz/simulation_card.py`
- `viz/rule_eval_card.py`
- `viz/variant_comparison_card.py`
- `viz/components/__init__.py`
- `viz/components/cell_pmf_heatmap.py`
- `viz/components/signal_action_grid.py`
- `viz/components/decision_parity_grid.py`
- `viz/components/funnel_strips.py`
- `viz/components/headline_banner.py`
- `viz/cli/archetype_card.py`, `viz/cli/simulation_card.py`, `viz/cli/rule_eval_card.py`, `viz/cli/variant_comparison_card.py`
- `viz/tests/test_archetype_card.py`, `test_simulation_card.py`, `test_rule_eval_card.py`, `test_variant_comparison_card.py`, `test_components.py`
- `pyproject.toml` *(declare the four packages + optional `[project.scripts]` entries)*

### Deletions

- `simulator/` (entire directory).
- `scripts/` (entire directory).
- `runs/<...>/comparison_to_prod.csv` — redundant with `scoring.json`. New runs don't write it; old runs keep theirs untouched.
- `runs/<...>/comparison_to_prod.md` — replaced by `simulation_card.html`. Same as CSV.
- `mab_optimizer.log` (stray repo-root file from previous runs).

## §3 Storage layout + CLI + data flow

### Storage tree

```
archetypes/
└── <merchant>/
    ├── <archetype_name>.json
    ├── <archetype_name>.archetype_card.html
    └── variants/
        ├── <variant_name>.json
        └── <variant_name>.archetype_card.html

runs/
├── index.csv                                  flat catalog of every run
└── <merchant>/
    ├── <archetype_name>/
    │   ├── baseline/<ts>/...                  V1-only sim
    │   └── <rule_name>/<ts>/...               V2 rule run
    └── variants/
        └── <variant_name>/
            ├── baseline/<ts>/...
            └── <rule_name>/<ts>/...
```

### Properties

- Multiple archetypes per merchant (different `--prior-strength`, different windows, different fitting methods) coexist as different `<archetype_name>.json` files.
- Multiple sims of the same archetype coexist as different `<ts>/` dirs; all params live in `meta.json`.
- The same rule across archetypes is browsable at parallel depths.
- Each diagnostic card lives next to its data. Opening any folder gives you the eyeball-check artifact.
- Cards are mutually addressable — `simulation_card.html` links to its source `archetype_card.html`; `rule_eval_card.html` links to the V1 baseline it's being compared against.

### `runs/index.csv` — flat catalog

One row per run, appended atomically (file-locked) by every run CLI. Columns:

`run_id, kind, merchant, archetype, rule, ts, seed, n_days, status, cells_converged, fidelity_pass, headline`

Reading is a one-liner from pandas. The future cross-run explorer reads only this CSV.

### CLI surface

**`archetype_lab/`:**
```
python -m archetype_lab.cli.fit --merchant TMC --name base
python -m archetype_lab.cli.fit --merchant TMC --name base_no_shrinkage --prior-strength 0
python -m archetype_lab.cli.design_variants --merchant TMC
python -m archetype_lab.cli.make_variants --merchant TMC --base base
```

**`evaluation/`:**
```
python -m evaluation.cli.run_baseline --merchant TMC --archetype base
python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection
python -m evaluation.cli.run_rule --merchant TMC --archetype variants/anti_baseline --rule long_tail_projection
python -m evaluation.cli.score --run-dir runs/tmc/base/baseline/<ts>      # idempotent rescore
python -m evaluation.cli.rebuild_index                                     # one-time backfill of runs/index.csv
```

`--archetype <name>` is a path-relative-to `archetypes/<merchant>/`. The runner resolves it via `shared/paths.py`. `meta.json` records the resolved path for self-describing run dirs.

**`viz/`:**
```
python -m viz.cli.archetype_card --merchant TMC --archetype base
python -m viz.cli.simulation_card --run-dir runs/tmc/base/baseline/<ts>
python -m viz.cli.rule_eval_card --run-dir runs/tmc/base/long_tail_projection/<ts>
python -m viz.cli.variant_comparison_card --merchant TMC --rule long_tail_projection
```

All viz commands are idempotent — re-runnable against an existing run dir without re-executing the sim.

### End-to-end data flow (one trace)

1. `python -m archetype_lab.cli.fit --merchant TMC --name base` → `archetypes/tmc/base.json` + `archetypes/tmc/base.archetype_card.html`. Eyeball the card.
2. `python -m archetype_lab.cli.design_variants --merchant TMC` + `make_variants --merchant TMC --base base` → variant archetypes + their cards.
3. `python -m evaluation.cli.run_baseline --merchant TMC --archetype base` → run dir + `scoring.json` + `simulation_card.html` + index row.
4. `python -m evaluation.cli.run_rule --merchant TMC --archetype variants/anti_baseline --rule long_tail_projection` → run dir + `rule_score.json` (incl. winner-correctness vs ground truth) + `rule_eval_card.html`.
5. `python -m viz.cli.variant_comparison_card --merchant TMC --rule long_tail_projection` → reads `runs/index.csv`, finds all variant runs of that rule, emits one comparison card.

## §4 Migration path

### Strategy

Four phased PRs. Tests stay green between each. Stoppable after any phase with the repo in a coherent state.

| Phase | What lands | LoC moved | Risk |
|---|---|---|---|
| 1 | `shared/` introduced; schemas + merchant_config + paths move there; `simulator/__init__.py` becomes a re-export shim. | ~340 | Low — pure relocation. |
| 2 | `archetype_lab/` introduced; fitting + generator + variants + their CLIs + tests move; CLI invocations change. | ~1,600 | Low–medium. |
| 3 | `evaluation/` introduced; runner + rules + run_baseline + run_variants + tests move; `simulator/` deleted; `evaluation/scoring.py` is a temporary re-export of the comparison logic from the still-living `scripts/compare_*.py`. | ~1,300 | Medium. |
| 4 | `viz/` introduced; comparison/rule_performance/variant_comparison scripts split into scoring math + viz cards; `scripts/` deleted; `runs/index.csv` activated; archetype dirs reshaped from flat to per-merchant subdirs. | ~1,500 + new code | Medium–high. |

### Phase 1 — `shared/`

1. Create `shared/` with `archetype_schema.py`, `merchant_config.py`, `paths.py`, `__init__.py`.
2. Update `simulator/fitting.py`, `generator.py`, `variants.py`, `runner.py`, `rules/*.py` imports.
3. Convert `simulator/__init__.py` to a re-export shim (so every existing caller still works unchanged).
4. Move `tests/test_archetype.py` → `shared/tests/test_archetype_schema.py`.
5. Add `schema_version: "1.0"` to `Archetype` JSON. Loader treats absent field as `"1.0"` (one-time grace) and rewrites on next save.

**Gate:** `pytest -q` green. 46 tests still pass.

### Phase 2 — `archetype_lab/`

1. Move `fitting.py`, `generator.py`, `variants.py` from `simulator/` to `archetype_lab/`.
2. Move `scripts/fit_archetype.py` → `archetype_lab/cli/fit.py` (rename); `design_variants.py`, `make_variants.py` similarly.
3. Add `--name` flag to `fit.py` (defaults to `"base"`). Output path becomes `archetypes/<merchant>/<name>.json`. One-time migration: any existing `archetypes/<merchant>.json` moves to `archetypes/<merchant>/base.json`.
4. `make_variants.py` writes to `archetypes/<merchant>/variants/`.
5. Update `simulator/__init__.py` shim to re-export from `archetype_lab/`.
6. Move `tests/test_fitting.py`, `test_generator.py`, `test_variants.py`, `test_sanity.py` → `archetype_lab/tests/`.
7. Update CLAUDE.md recipes for the new CLI invocations.

**Gate:** `pytest -q` green; `python -m archetype_lab.cli.fit --merchant TMC --name base` produces an archetype identical (modulo timestamp) to the old script.

### Phase 3 — `evaluation/`, delete `simulator/`

1. Move `simulator/runner.py` → `evaluation/runner.py`; `simulator/rules/` → `evaluation/rules/`.
2. Move `scripts/run_baseline.py` → `evaluation/cli/run_baseline.py`; `scripts/run_variants.py` → `evaluation/cli/run_rule.py` (rename — it's the "V1 + V2 rule" command). Both add `--archetype <name>` flag; baseline output dir becomes `runs/<merchant>/<archetype>/baseline/<ts>/`, rule output becomes `runs/<merchant>/<archetype>/<rule>/<ts>/`.
3. (Optional, default off:) one-time shell loop that moves existing `runs/<merchant>/<ts>/` into `runs/<merchant>/base/baseline/<ts>/`. Default: skip; let old runs age out.
4. Add placeholder `evaluation/scoring.py` that re-exports `compare_to_prod` and `compare_rule_to_baseline` from the still-living `scripts/` files. Keeps the auto-compare hook in `run_baseline.py` working.
5. Move `tests/test_runner.py`, `test_rules.py` → `evaluation/tests/`.
6. Delete `simulator/` (now empty).
7. Update CLAUDE.md.

**Gate:** `pytest -q` green; new run command produces a run dir; auto-compare still produces `comparison_to_prod.md` (via the temporary re-export — properly split in Phase 4).

### Phase 4 — `viz/`, split comparison scripts, new artifacts, index

1. Create `viz/` + `viz/components/` + `viz/cli/`. Build the chart helpers.
2. Split `compare_to_prod.py` into `evaluation/scoring.py:score_vs_prod` (writes `scoring.json`) + `viz/simulation_card.py` (renders the card). Drop `comparison_to_prod.md/.csv` for new runs.
3. Split `compare_rule_to_baseline.py` similarly into `score_vs_baseline` + `rule_eval_card.py`. Writes `rule_score.json`.
4. Split `rule_performance.py` and `variant_comparison.py` into scoring math (folded into `evaluation/scoring.py`) and viz cards.
5. Build `viz/archetype_card.py` from scratch.
6. Wire `evaluation/cli/run_baseline.py` and `run_rule.py` to call viz at the end of each run.
7. Wire `archetype_lab/cli/fit.py` and `make_variants.py` to call `viz.archetype_card.render(...)` after writing the JSON.
8. Implement `runs/index.csv` appender. Add backfill command `python -m evaluation.cli.rebuild_index` that walks existing run dirs and reconstructs the index.
9. Add `viz/tests/` golden-file render tests.
10. Delete `scripts/` entirely.
11. Update CLAUDE.md exhaustively (new dir map, recipes, artifact schemas, card conventions).

**Gate:** `pytest -q` green; each card opens as renderable HTML (manual eyeball); `runs/index.csv` populated.

### Cross-cutting

- **In-flight V2 rule work is paused.** Rules resume against the new layout after Phase 4 merges.
- **Worktrees optional.** Each phase = one PR; worktree only matters if parallel non-refactor work is happening.
- **CLAUDE.md updated incrementally** at each phase boundary, not batched at the end (otherwise it misleads you during Phases 2–3).
- **`pyproject.toml` added in Phase 1** to declare the packages; updated as each new package is introduced.

### Rollback

Each phase is one PR; revert is `git revert <merge-sha>`. Phases 1–3 preserve existing artifact filenames via shims, so a mid-refactor revert doesn't strand the repo.

## §5 Tests + error handling

### Test layout (per-compartment)

```
shared/tests/
├── test_archetype_schema.py
├── test_run_schema.py             new
├── test_merchant_config.py
└── test_paths.py                  new

archetype_lab/tests/
├── test_fitting.py
├── test_generator.py
├── test_variants.py
└── test_sanity.py                 aggregate-window fidelity gate

evaluation/tests/
├── test_runner.py
├── test_rules.py
└── test_scoring.py                new

viz/tests/
├── test_archetype_card.py         new
├── test_simulation_card.py        new
├── test_rule_eval_card.py         new
├── test_variant_comparison_card.py  new
└── test_components.py             new

tests/                              top-level only
├── conftest.py                    tmc_config fixture, visible to all compartments
└── test_smoke.py                  full pipeline: fit → run → score → render. @pytest.mark.smoke
```

`pytest` from repo root discovers everything via top-level `conftest.py`. Compartment-scoped runs: `pytest archetype_lab/`. Smoke: `pytest -m smoke`. `pytest.ini` gains a `markers = smoke` line.

### Coverage gate that must stay green at every phase boundary

The 46 existing tests + new schema tests added in Phase 1 + the smoke test by the end of Phase 4.

### Error handling at compartment boundaries

Five failure classes, all handled the same way: **fail fast at the boundary with a clear diagnostic; never silently degrade**.

| Failure mode | Caught where | Behavior |
|---|---|---|
| Missing artifact (`archetypes/tmc/foo.json` doesn't exist) | `shared/paths.py:archetype_path` | `FileNotFoundError(f"archetype 'foo' not found for merchant TMC at {p}")` |
| Malformed artifact (hand-edited JSON breaks schema) | `shared/run_schema.py` validators on read | `ValueError` with field path + expected type |
| Stale schema (`scoring.json` from old code under new code) | `schema_version` check on read | Clear "rerun the scoring step against this run dir" message |
| Missing prerequisite (`viz.simulation_card.render(run_dir)` but no `scoring.json` in dir) | viz card entry function | "Run `python -m evaluation.cli.score --run-dir <p>` first" |
| Inconsistent inputs (TMC archetype + non-TMC V1 config) | `evaluation/runner.py` startup | Compare `archetype.merchant_id` to `MerchantConfig.merchant_id`; raise on mismatch |

### Schema versioning

Every cross-compartment artifact carries `schema_version: "1.0"` as a top-level field — `Archetype` JSON, `scoring.json`, `rule_score.json`, `meta.json`. Validators check compatibility on read. Phase 1 introduces the field on `Archetype` JSON; absent values treated as `"1.0"` (one-time grace) and rewritten on next save. Phase 4 introduces it on the new artifacts from day one.

### Test data

- `data/TMC/*.csv` — canonical merchant fixture; everything that needs real-ish data uses this.
- `archetype_lab/tests/fixtures/` — tiny synthetic CSVs for edge cases.
- `viz/tests/fixtures/` — small synthetic `scoring.json` / `rule_score.json` / archetype JSON for golden-file render tests, so viz tests don't have to first invoke the upstream compartments.

## Open questions / decisions explicitly deferred

- **Cross-run interactive browser.** `runs/index.csv` is the foundation. The browser itself (static-site generator over the tree, or a Streamlit-style live app) is Phase-5+ ambition, not in scope here.
- **Whether to switch `runs/index.csv` to parquet.** Default CSV until file exceeds ~10k rows. Easy switch later.
- **Whether to ship bin scripts (`mab-fit`, `mab-run`, `mab-card-archetype`)** via `pyproject.toml` `[project.scripts]`. Default: no — `python -m <pkg>.cli.<cmd>` is sufficient for now.
- **Whether to pull the interactive HTML-report skill (`~/.claude/skills/mab-report/`) into the repo.** Default: no — repo viz is the per-step cards; the interactive HTML stays as a user-level tool that consumes the repo's run artifacts. Revisit if the user-level skill becomes operationally critical.

## Success criteria

- Top-level repo layout matches the §1 tree.
- 46+ existing tests green; new schema, scoring, and card tests added (target ~55–65 tests total).
- Smoke test exercises the full pipeline end-to-end.
- Three diagnostic cards exist and render: `archetype_card.html`, `simulation_card.html`, `rule_eval_card.html`. Plus the cross-variant comparison card.
- `runs/index.csv` populated with rows for every new run.
- CLAUDE.md reflects the new layout and recipes.
- A user can run `python -m archetype_lab.cli.fit --merchant TMC --name base`, then `python -m evaluation.cli.run_baseline --merchant TMC --archetype base`, then open the resulting card and visually validate the step without reading any CSV.
