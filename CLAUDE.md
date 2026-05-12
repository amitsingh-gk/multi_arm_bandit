# MAB_V2 — Simulator + V1 Baseline Workspace

## What's in this project

A synthetic-data simulator that drives the production MAB optimizer (V1, in `../MAB_prod/`, kept read-only) day by day for offline experimentation. The original simulator + sanity tests + a fitted TMC archetype + sim-vs-prod auto-comparison incl. decision parity is built. The repo is mid-compartmentalization (see `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md`): Phases 1–2 of 4 are complete (the `shared/` and `archetype_lab/` packages are stood up); Phases 3–4 (stand up `evaluation/` and `viz/`) are next. Test suite is at **81 passing**.

## Directory map

```
MAB_V2/
├── shared/                       schemas + cross-cutting (Phase 1)
│   ├── archetype_schema.py
│   ├── merchant_config.py
│   ├── paths.py
│   └── tests/
├── archetype_lab/                Compartment 1 (Phase 2)
│   ├── fitting.py
│   ├── generator.py
│   ├── variants.py
│   ├── cli/                      fit.py, design_variants.py, make_variants.py
│   └── tests/                    test_fitting/generator/variants/sanity
├── simulator/                    transitional re-export shim (removed in Phase 3)
├── scripts/                      remaining scripts (move in Phase 3-4)
├── tests/                        conftest.py + remaining tests
├── data/                         per-merchant inputs (unchanged)
│   └── TMC/
│       ├── signals.csv           TMC's daily request log
│       ├── experiment.csv        TMC's prod day-on-day per-arm metrics
│       ├── spg.csv               TMC's Day-1 grid: 27 cells × 4 treatment arms
│       ├── config.json           merchant_id, name, flag_meanings, V1 prod settings
│       └── variants_spec.json    declarative N-variant spec
├── archetypes/                   NEW layout per-merchant archetype storage
│   └── <merchant>/
│       ├── base.json
│       └── variants/<name>.json
├── runs/                         NEW layout per-merchant run output
│   └── <merchant>/
│       ├── base/baseline/<timestamp>/
│       └── variants/<variant_name>/<timestamp>/
├── docs/                         Specs and design notes
├── CLAUDE.md, plan.md, pytest.ini, pyproject.toml
```

## Module reference

Schemas + cross-cutting code live under `shared/`. Archetype-fitting / synthetic-data code lives under `archetype_lab/`. Day-by-day V1 driving (`runner.py`, `rules/`) still lives under `simulator/` in this Phase-2 state — Phase 3 moves it to `evaluation/`. V1 itself is imported into the runner via `sys.path` insertion to `../MAB_prod/`.

### `shared/archetype_schema.py` — Per-merchant fitted parameters

- `Archetype` — a serializable dataclass holding everything needed to drive one simulated day:
  - `daily_total_requests: NormalParams` — `{mean, std}` for daily volume.
  - `daily_signal_population_rate: NormalParams` — fraction of total requests with signals populated.
  - `daily_eligible_among_populated_rate: NormalParams` — fraction of populated requests eligible.
  - `joint_cell_pmf: Dict[Cell, float]` — observed joint over the 27 (S1, S2, S3) cells.
  - `signal_marginal_pmf` / `signal_cr_marginal` — per-signal marginal PMFs and per-value CRs (named via `flag_meanings`).
  - `signal_action_truth: Dict[(Cell, Action), SignalActionTruth]` — per-(cell, action) CR + prepaid_rate. By default (prior_strength=0) this is the merchant's empirical observation for any pair with n≥1, with a merchant-wide fallback for n=0. Each entry carries `historical_weight ∈ [0, 1]` (1.0 for observed, 0.0 for fallback). Pass `prior_strength > 0` to fit_archetype to apply Beta-Binomial shrinkage toward merchant-wide.
  - `merchant_wide_action_truth: Dict[Action, ActionTruth]` — per-arm CR/prepaid averaged across cells (used as the n=0 fallback and as the shrinkage prior when enabled).
  - `provenance` — fit-time metadata + the **empirical 14-day series** (`empirical_daily_total`, `empirical_daily_signal_population_rate`, `empirical_daily_eligible_rate`, `empirical_daily_cr`) plus aggregate empirical metrics. Persisted so a future refit to a different distribution family does not need to re-read source CSVs.
- `Archetype.fidelity_summary()` — returns `{n_signal_action_pairs, weighted_historical_fraction, low_weight_pairs, low_weight_traffic_share}`. How much of the archetype's signal-action grid is actually grounded in observed data.
- `Archetype.to_json(path)` / `Archetype.from_json(path)` — round-trip to disk. Each archetype JSON carries `schema_version="1.0"`; legacy files without the field load with grace and get the field on next save.
- `NormalParams(mean, std)` — used for the three daily quantities. Generator clips draws to valid ranges.

### `shared/paths.py` — Path conventions

- `archetype_path(repo_root, merchant, name)` → `archetypes/<merchant_lower>/<name>.json`
- `variant_archetype_path(repo_root, merchant, name)` → `archetypes/<merchant_lower>/variants/<name>.json`
- `archetype_card_path` / `variant_archetype_card_path` → diagnostic HTML cards (built in Phase 4) sibling to each JSON
- `run_dir(repo_root, merchant, archetype=..., kind=..., ts=...)` → `runs/<merchant_lower>/<archetype>/<kind>/<ts>/`
- `runs_index_path(repo_root)` → `runs/index.csv` (the flat catalog activated in Phase 4)
- All functions reject empty names and `..` traversal in the merchant-relative segments.

### `archetype_lab/fitting.py` — Fit an archetype from CSV sources

- `fit_archetype(merchant_id, merchant_name, signals_csv, experiment_csv, flag_meanings, prior_strength=0.0, experiment_end_date=None)` → `Archetype`. Composes:
  - `overlap_dates` — intersection of dates in both CSVs.
  - `fit_daily_totals` → `NormalParams` from per-day request counts.
  - `fit_funnel_rates` → two `NormalParams` (signals-populated rate, eligible-among-populated rate).
  - `fit_joint_cell_pmf` — joint PMF over 27 cells from the experiment csv, weighted by `requests`.
  - `fit_merchant_wide_action_truth` — per-arm CR/prepaid (5 entries, including `('control', 'control')`).
  - `fit_signal_action_truth` — per-(cell, action) CR. Default `prior_strength=0` means: empirical CR for any pair with n≥1, merchant-wide fallback for n=0. Pass `prior_strength>0` to apply Beta-Binomial shrinkage: `cr_post = (orders + prior_strength × mw.cr) / (n + prior_strength)`.
  - `fit_signal_marginals` — per-signal marginal PMF + per-value CR, keyed by signal name.
- **Default is no shrinkage** — preserves cell-to-cell heterogeneity, which is essential for testing convergence on long-tail signals where smoothing erases the very thing we want to study. Increase `prior_strength` only if a specific experiment needs it.

### `archetype_lab/generator.py` — One simulated day

- `SimulatorGenerator(archetype, rng).step(state) → (metrics_df, audit)` — five-layer pipeline:
  1. Volume — `Normal(mean, std)` clipped ≥ 0, rounded.
  2. Funnel — two-step `Normal` draws clipped to [0, 1].
  3. Cell assignment — multinomial over 27 cells using `joint_cell_pmf`.
  4. Action allocation — multinomial across the 5 arms using V1's `population_percentage`, with eliminated arms zeroed and their share donated to the cell's best remaining arm.
  5. Outcomes — `orders ~ Binomial(n, cr)`, `prepaid ~ Binomial(orders, prepaid_rate)` from `signal_action_truth`. `historical_weight` carries through to the audit row.
- `metrics_df` schema: `S1, S2, S3, A1, A2, requests, orders, prepaid_orders, conversion_rate, prepaid, historical_weight`. The metric column names match TMC's prod V1 config (`optimizing_metric="conversion_rate"`, `sufficing_metric="prepaid"`); pass overrides if simulating a merchant whose prod V1 uses different names.

### `shared/merchant_config.py` — Per-merchant config + path resolution

- `MerchantConfig` — resolved paths + metadata + nested `V1Config`. The path properties (`archetype_path`, `runs_dir`, `variants_dir`, `variant_runs_dir`) return the **new per-merchant layout** post-Phase-2: `archetype_path` → `archetypes/<merchant>/base.json`, `runs_dir` → `runs/<merchant>/base/baseline/`, `variants_dir` → `archetypes/<merchant>/variants/`, `variant_runs_dir` → `runs/<merchant>/variants/`. These hard-code "base" as the archetype name — callers that want non-default archetypes use `shared.paths` functions directly.
- `load_merchant_config(merchant, repo_root) → MerchantConfig` — case-insensitive lookup of `data/<merchant>/`, parses `config.json`. Single point of truth used by all scripts and `tests/conftest.py`.

### `simulator/runner.py` — Glue: V1 + simulator end to end (still in `simulator/`; Phase 3 moves to `evaluation/runner.py`)

- `run_simulation(archetype, max_days, seed, spg_path, optimizing_threshold=0.01, sufficing_threshold=0.015, control_population_percentage=0.2, min_orders_for_convergence=200, optimizing_metric="conversion_rate", sufficing_metric="prepaid") → result dict`. Loads the merchant SPG csv as Day-1 grid, initializes V1 state (using `archetype.flag_meanings`), loops day by day calling `gen.step` then `MABOptimizer.update_arm`, exits on `status="completed"` or `max_days`. Returns `final_state, audit_log, metrics_history, days_run, status, day1_sp`.
- **`spg_path` is required** — the runner is merchant-agnostic; callers pass the merchant's SPG explicitly. **Defaults match TMC's prod V1 config** (1pp / 1.5pp thresholds, 200 min orders, `conversion_rate` / `prepaid` metric names). For another merchant, pass that merchant's prod thresholds and metric names from its `MerchantConfig.v1` — otherwise the baseline comparison is apples-to-pears.

### `archetype_lab/variants.py` — Alternate-behavior archetypes

- `make_variant(base, winner_per_cell, lift_pp) → Archetype`. Synthesizes a variant whose volume profile, funnel rates, joint cell PMF, signal marginals, and merchant-wide action truth all carry over from `base`; only the per-(cell, action) `signal_action_truth` is rebuilt: the chosen winner for each cell gets `mw[winner].cr + lift_pp` (clipped to [0, 1]); other actions keep their merchant-wide CR. `historical_weight = 0` on every pair (synthetic). Provenance gains `variant_of`, `variant_lift_pp`, `variant_winner_per_cell`, and `fitted_from_history=False`.
- This is the research instrument for m·n test beds: m base merchants × n behavior variants. **No variant JSONs are checked in.** The gate to generating any: aggregate fidelity tests in `archetype_lab/tests/test_sanity.py` green for the corresponding base merchant.

## Recipes

### Onboard a new merchant (e.g. PlumGoodness)

```bash
mkdir -p data/PlumGoodness
# drop signals.csv, experiment.csv, spg.csv into data/PlumGoodness/
# create data/PlumGoodness/config.json with merchant_id, name, flag_meanings,
# experiment_{start,end}_date, and v1_config matching their prod V1 settings
python -m archetype_lab.cli.fit --merchant PlumGoodness --name base
python scripts/run_baseline.py --merchant PlumGoodness   # Phase 3 will replace with `python -m evaluation.cli.run_baseline`
pytest archetype_lab/tests/test_sanity.py -v   # confirm aggregate fidelity is green
```

No Python edits required to add a merchant. The `data/<MERCHANT>/config.json` is the single place merchant-specific settings live. See `data/TMC/config.json` for the schema.

### Fit a merchant archetype

```bash
python -m archetype_lab.cli.fit --merchant TMC --name base
# optional: --prior-strength <float>  (default 0)
```

Reads `data/<merchant>/{signals,experiment}.csv` + `config.json`, writes `archetypes/<merchant_lower>/<name>.json` (the `--name` defaults to `base`), prints the fidelity summary. Multiple archetypes per merchant coexist (e.g., `base`, `base_no_shrinkage`) under `archetypes/<merchant_lower>/`.

### Run a baseline simulation against V1 (auto-compares vs prod)

```bash
python scripts/run_baseline.py --merchant TMC
# optional: --max-days, --seed, --archetype, --spg, --optimizing-threshold,
#           --sufficing-threshold, --start-date, --no-compare
```

Loads the default `archetypes/<merchant_lower>/base.json`, runs `run_simulation` with the merchant's V1 config from `data/<merchant>/config.json`, persists outputs to `runs/<merchant_lower>/base/baseline/<timestamp>/`: `day_on_day.csv`, `daily_summary.csv`, `final_grid.csv`, `meta.json`, `mab_optimizer.log`. **Then automatically compares to prod day-on-day** and writes `comparison_to_prod.csv` + `.md` into the same run dir. Stdout shows: overall + per-arm + per-(cell, arm) summary + **decision parity (per-cell V1 outcomes: prod vs sim)**, plus a two-line PASS / DECISION PARITY summary. (Phase 4 will split this into `evaluation/scoring.py` + `viz/simulation_card.py` writing `scoring.json` + `simulation_card.html`.)

### Verify an archetype against its source merchant

```bash
pytest archetype_lab/tests/test_sanity.py -v
```

Aggregate-window fidelity (CR ±2pp, prepaid ±2pp, cell-distribution L1 < 0.05, top-N pairs ±3pp, funnel volumes ±10%) plus a daily-CR variance-signature ratio bracket. Skipped automatically for archetypes whose `provenance.fitted_from_history` is False (library-synthesized merchants, variants). Reads the merchant data via `tests/conftest.py:tmc_config` → `load_merchant_config("TMC", REPO)`.

### Compare a simulator run to the prod day-on-day file

```bash
python scripts/compare_to_prod.py --merchant TMC
# uses the most recent runs/<merchant_lower>/<timestamp>/ unless --run-dir is passed
```

Writes `comparison_to_prod.csv` and `comparison_to_prod.md` into the run dir with five tables:
1. **overall** — total volumes, aggregate CR, aggregate prepaid_rate, control share. PASS at ±2pp CR / ±2pp prepaid / ±3pp share.
2. **per_arm** — same metrics broken down by `(A1, A2)`. 5 rows.
3. **per_cell** — same metrics broken down by signal-state cell. 27 rows.
4. **per_cell_arm_summary** — distribution of per-pair CR deltas across all 135 (cell, action) pairs (mean / median / max abs delta, count within ±2pp / ±5pp).
5. **decision_parity** — per-cell V1 decision timeline: when prod converged vs when sim did, terminal state (`control_only` / `treatment_winner` / `in_progress`), and the winning arm. The most important table for convergence research — aggregate fidelity is necessary but not sufficient.

### Decision-parity comparison

The `decision_parity` table answers: did V1 make the *same decisions* on simulated TMC data as it made on prod TMC data? Per cell, it records:
- `prod_converged` / `sim_converged` — day index when V1 reached a terminal state (control wins or one treatment wins). `None` means still in progress at the end of the window.
- `prod_state` / `sim_state` — `control_only`, `treatment_winner`, or `in_progress`.
- `prod_winner` / `sim_winner` — the winning arm (or the highest-pp arm if not converged).
- `state_match`, `winner_match` — booleans.

Headline numbers from the auto-comparison: `converged in both: X/27`, `state match (among both): Y/X`, `winner match (among both): Z/X`. We deliberately compute match rates only over cells that converged in *both* sides — counting `(None == None)` as a match would inflate the number with cells where nothing happened.

**Visibility limit:** day-on-day snapshots are taken *before* V1's daily `update_arm` call, so a convergence event on the final day of the window is invisible (would show on day N+1, which doesn't exist in the data). Both prod and sim are subject to this limit symmetrically — apples-to-apples.

### Design + generate N variants of a merchant (gated)

Two stages — designing the spec from prod data, then materializing variant archetypes from it.

```bash
# 1. Confirm base sanity is green BEFORE generating variants:
pytest archetype_lab/tests/test_sanity.py -v

# 2. Design 5 mixed variants from prod data + write spec + visualization grid:
python -m archetype_lab.cli.design_variants --merchant TMC
#    writes data/TMC/variants_spec.json
#    writes data/TMC/variant_winners_grid.csv (27 rows × 5 variant columns + baseline)

# 3. Materialize variant archetypes from the spec:
python -m archetype_lab.cli.make_variants --merchant TMC --force
#    writes archetypes/tmc/variants/<name>.json for each entry
```

**`design_variants.py` does the data-driven heavy lifting.** It reads the merchant's prod day-on-day file, computes per-(cell, action) orders + CR over the experiment window, and produces 5 mixed variant patterns:

| variant | winner-per-cell rule | lift_pp |
|---|---|---|
| `baseline_projected` | per-cell, winner = arm with highest observed CR (projected forward when sample is below `min_orders_for_convergence`) | +2pp |
| `anti_baseline` | per-cell, winner = treatment arm with the LOWEST CR (stress-test: can a rule promote an underperformer?) | +2.5pp |
| `s1_correlated` | winner depends only on S1 value (L/M/H → 3 different arms) | +3pp |
| `s2_correlated` | winner depends only on S2 value (L/M/H → 3 different arms) | +2.5pp |
| `round_robin_balanced` | 4 treatment arms cycle across cells by volume rank — each treatment wins ~7 cells | +3pp |

The resulting `variant_winners_grid.csv` is the visualization. One row per cell, columns: `S1,S2,S3, cell_total_requests, cell_total_orders, cell_min_arm_orders, low_confidence, baseline_winner, baseline_winner_cr, baseline_winner_orders, V1_baseline_projected, V2_anti_baseline, V3_s1_correlated, V4_s2_correlated, V5_round_robin_balanced`. `low_confidence=TRUE` flags cells where any arm has <`min_orders_for_convergence` orders in the prod window — for TMC, that's 25/27 cells, so the baseline column is mostly projection. The grid lets you see the entire variant design at a glance and audit which cells pick which winners.

To customize the patterns, edit the `S1_CORRELATED` / `S2_CORRELATED` / `ROUND_ROBIN_ARMS` / `VARIANT_LIFTS` dicts at the top of `archetype_lab/cli/design_variants.py` and re-run.

Spec format (machine-readable, hand-editable if you prefer):

```json
{
  "variants": [
    {"name": "X", "winner": [1, 1], "lift_pp": 0.02},
    {"name": "Y", "winners": {"L,L,L": [0, 1], "*": [1, 0]}, "lift_pp": 0.03},
    {"name": "Z", "winners": {"L,L,L": ["control","control"], "...": []}, "lift_pp": 0.025}
  ]
}
```

- `winner: [a1, a2]` — uniform shorthand: every cell gets this winner.
- `winners: {...}` — per-cell map keyed `"S1,S2,S3"`; `"*"` is the default for unlisted cells.
- Treatment arms: `[0|1, 0|1]`. Control: `["control", "control"]`.
- `lift_pp` — strictly > 0; absolute probability units (0.02 = +2pp).

**Variants are gated.** Neither `design_variants.py` nor `make_variants.py` enforces sanity-test pass — the user is responsible for running `pytest archetype_lab/tests/test_sanity.py` and confirming green before generating variants. Otherwise downstream "rule X converges in N days" claims rest on an unverified simulator.

### Run a variant through V1 (no prod comparison)

```bash
python scripts/run_variants.py --merchant TMC                                  # all variants in archetypes/tmc/variants/
python scripts/run_variants.py --merchant TMC --variant baseline_projected
# optional: --max-days (default 60), --seed, --start-date
```

Per-variant output: `runs/<merchant_lower>/variants/<variant_name>/<timestamp>/{day_on_day,daily_summary,final_grid,meta,mab_optimizer.log}`. **No `comparison_to_prod` step** — variants are synthetic, the variant's own `provenance.variant_winner_per_cell` + `variant_lift_pp` are the ground truth for downstream convergence-rule scoring.

## V1 reference

V1 lives at `../MAB_prod/mab_production_code_redesigned.py`, **read-only**. Three public methods on `MABOptimizer`:

1. `initialise_mab_state(...)` — builds the per-arm grid from a network SPG DataFrame.
2. `update_arm(experiment_state, metrics_df, optimizing_threshold, sufficing_threshold)` → `(new_state, results_dict)`. Daily ingest: accumulates per-arm requests/orders, eliminates arms failing thresholds, redistributes traffic, sets `state['status']`.
3. `get_experiment_info(state, info_type)` — read-only summary/best-actions/production queries.

Convergence (per signal group) requires: all candidates ≥ `min_orders_for_convergence` + control ≥ same threshold; at least one arm beats control by `optimizing_threshold` on the optimizing metric AND by `sufficing_threshold` on the sufficing metric. V1 marks `status="completed"` when *all* signal groups have decided.

**TMC's prod V1 config** (the one this repo's defaults match), recorded in `data/TMC/config.json`: `optimizing_metric="conversion_rate"`, `sufficing_metric="prepaid"`, `optimizing_threshold=1pp` (= 0.01), `sufficing_threshold=1.5pp` (= 0.015), `min_orders_for_convergence=200`, `control_population_percentage=0.2`. Other merchants will have different settings — record them in `data/<merchant>/config.json` and the scripts pick them up automatically. CLI flags on `run_baseline.py` (e.g. `--optimizing-threshold`) are still available for one-off overrides.

### Sufficing-metric semantics: deployed-V1 vs intended

The deployed V1 evaluates an arm's sufficing metric as a **positive-improvement requirement** — `(treatment − control) ≥ +sufficing_threshold` (see `../MAB_prod/mab_production_code_redesigned.py:1796` elimination check, `:1845` and `:1871` success checks). The **original docstring intent** (`:1551`: "Minimum improvement over control") was a **guardrail** — sufficing_threshold was meant to be applied with the opposite sign convention, allowing any treatment that doesn't drop sufficing by more than the threshold. The two interpretations got conflated when the operator was ported into code; the deployed behavior is positive-improvement, not guardrail.

The practical consequence on TMC: prepaid_rate is essentially flat across all arms (~99% with deltas <1pp). Under the intended guardrail every arm passes; under the deployed rule no treatment clears the +1.5pp positive bar, so V1 eliminates all treatments and ships control. This is the dominant reason 25/27 TMC cells stay `in_progress` or converge to `control_only`.

Implication for the variant pipeline: `data/<merchant>/variant_winners_grid.csv:baseline_winner` picks the arm with highest CR per cell (effectively reflecting the intended guardrail semantics — no arm in TMC drops prepaid enough to be screened out). It can therefore disagree with `comparison_to_prod.md:decision_parity` (which reflects deployed V1's actual decision). Both views are correct in their own world; the disagreement is the docstring/implementation gap, not a bug in either artifact. V1 stays read-only — this is a property to bear in mind, not a fix-V1 task.

We don't modify V1 — the whole point of running V2 against the same V1 is so that any V2 wins are apples-to-apples.

## Glossary

- **Signal** — one of the per-request features V1 buckets on (S1=high_aov, S2=prepaid_perc, S3=model_risk). Each takes a value in `{L, M, H}`.
- **Action** — one of the per-request choices V1 makes. Two action positions (A1=show_method_pricing, A2=show_upi_preferred_panel), each `{0, 1}` for treatment plus the literal `('control', 'control')` arm. 4 treatment combos + 1 control = 5 arms.
- **Cell** — a signal-state tuple `(S1, S2, S3)`. 27 cells total.
- **Signal-action (pair)** — a `(Cell, Action)` pair. 27 cells × 5 arms = 135 pairs in TMC's grid. The thing whose CR + prepaid_rate is the load-bearing per-pair quantity.
- **Archetype** — a per-merchant fitted bundle of distributional parameters (volume, funnel, cell PMF, signal-action truth, merchant-wide truth). What the simulator draws from each day.
- **Variant** — a synthetic alternate-behavior archetype built on top of one merchant's volume/structure profile, with a chosen winner per cell + a CR lift. Used to manufacture m·n test beds for convergence-rule research.
- **historical_weight** — `n_requests / (n_requests + prior_strength)` for a (cell, action). At default `prior_strength=0`: 1.0 for any observed pair, 0.0 for n=0 fallback to merchant-wide. With shrinkage enabled: continuous between 0 and 1.

## Conventions

- **V1 is read-only.** All V2 changes are additive in this workspace.
- **Baseline first.** Every experiment reports against a V1 baseline run.
- **Predict before you run.** The `mab-deep-think` skill formalizes this — write down expected simulator outcome before executing.
- **Reviewers, not rubber stamps.** When dispatching `lead-ds-critic`, `logic-reviewer`, `explainability-reviewer`, or `simulator-design-reviewer`, give them enough context (paths, what changed, what the claim is) to disagree usefully.
- **Auditable fidelity.** Every (cell, action) pair carries `historical_weight ∈ [0, 1]`. At the default no-shrinkage setting it's binary (1.0 = observed, 0.0 = fallback). Inspect via `archetype.fidelity_summary()`.
- **Variants are gated.** No variant archetype JSONs land on disk until baseline fidelity is green.
- **Prod-config parity is mandatory.** The simulator's V1 thresholds and metric names must match the merchant's actual prod V1 config; otherwise the baseline comparison is apples-to-pears. Pass overrides via `run_simulation` (or `--optimizing-threshold` / `--sufficing-threshold` on the CLI) when simulating a merchant whose prod settings differ from TMC's.
- **Cross-merchant aggregation deferred.** The signal library / Branch-B (synthesize an unknown merchant from a library of known ones) was removed because the current research goal is testing convergence rules on variants of merchants we *do* have data for. Re-add when we need to cold-start an unknown merchant.
