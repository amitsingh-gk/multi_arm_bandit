# MAB_V2 — Simulator + V1 Baseline Workspace

## What's in this project

A synthetic-data simulator that drives the production MAB optimizer (V1, in `../MAB_prod/`, kept read-only) day by day for offline experimentation. The original simulator + sanity tests + a fitted TMC archetype + sim-vs-prod auto-comparison incl. decision parity is built. The repo is mid-compartmentalization (see `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md`): Phases 1–2 of 4 are complete (the `shared/` and `archetype_lab/` packages are stood up). Phase 3 (`evaluation/`) is still pending. **A slice of Phase 4 (`viz/`) landed early** — four HTML cards (`rule_eval_card`, `variant_comparison_card`, `merchant_leaderboard_card`, `variant_rules_card`) over existing run CSVs, covering the per-rule / per-merchant / per-merchant-variant rollups. The remaining Phase 4 work — `archetype_card`, `simulation_card`, `runs/index.csv`, the scoring split, the smoke test, and `scripts/` deletion — is still ahead (see `docs/superpowers/plans/2026-05-12-mab-v2-phase4-viz.md`). Test suite is at **102 passing**.

## Directory map

```
MAB_V2/
├── shared/                       schemas + cross-cutting (Phase 1)
│   ├── archetype_schema.py
│   ├── merchant_config.py
│   ├── paths.py
│   └── tests/
├── archetype_lab/                Compartment 1 (Phase 2): code + the data it produces
│   ├── fitting.py                fitter (CSV → Archetype JSON)
│   ├── generator.py              generator (Archetype + RNG → one simulated day)
│   ├── variants.py               variant synthesizer
│   ├── cli/                      fit.py, design_variants.py, make_variants.py
│   ├── tests/                    test_fitting/generator/variants/sanity
│   └── archetypes/               fitted-archetype JSON storage (data, nested in package)
│       └── <merchant>/
│           ├── base.json
│           └── variants/<name>.json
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
├── runs/                         per-merchant run output
│   └── <merchant>/
│       ├── base/baseline/<date>_run_<NN>/
│       └── variants/<variant_name>/<date>_run_<NN>/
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

### `shared/paths.py` — Path conventions + run-dir naming

- **Run-dir naming:** every new run is written under `<parent>/<YYYY-MM-DD>_run_<NN>/` (2-digit zero-padded N, so lex sort = chronological sort up to 99 runs/day). The shared helper `next_run_name(parent)` returns the next available name; `latest_run_dir(parent)` returns the most recent match; `RUN_NAME_PATTERN` is the canonical regex used by every reader. Earlier ISO-Z timestamps (`2026-05-08T06-16-35Z`) are not generated anymore.
- `archetype_path(repo_root, merchant, name)` → `archetype_lab/archetypes/<merchant_lower>/<name>.json`
- `variant_archetype_path(repo_root, merchant, name)` → `archetype_lab/archetypes/<merchant_lower>/variants/<name>.json`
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

- `MerchantConfig` — resolved paths + metadata + nested `V1Config`. The path properties (`archetype_path`, `runs_dir`, `variants_dir`, `variant_runs_dir`) return the **new per-merchant layout** post-Phase-2: `archetype_path` → `archetype_lab/archetypes/<merchant>/base.json`, `runs_dir` → `runs/<merchant>/base/baseline/`, `variants_dir` → `archetype_lab/archetypes/<merchant>/variants/`, `variant_runs_dir` → `runs/<merchant>/variants/`. These hard-code "base" as the archetype name — callers that want non-default archetypes use `shared.paths` functions directly.
- `load_merchant_config(merchant, repo_root) → MerchantConfig` — case-insensitive lookup of `data/<merchant>/`, parses `config.json`. Single point of truth used by all scripts and `tests/conftest.py`.

### `simulator/runner.py` — Glue: V1 + simulator end to end (still in `simulator/`; Phase 3 moves to `evaluation/runner.py`)

- `run_simulation(archetype, max_days, seed, spg_path, optimizing_threshold=0.01, sufficing_threshold=0.015, control_population_percentage=0.2, min_orders_for_convergence=200, optimizing_metric="conversion_rate", sufficing_metric="prepaid") → result dict`. Loads the merchant SPG csv as Day-1 grid, initializes V1 state (using `archetype.flag_meanings`), loops day by day calling `gen.step` then `MABOptimizer.update_arm`, exits on `status="completed"` or `max_days`. Returns `final_state, audit_log, metrics_history, days_run, status, day1_sp`.
- **`spg_path` is required** — the runner is merchant-agnostic; callers pass the merchant's SPG explicitly. **Defaults match TMC's prod V1 config** (1pp / 1.5pp thresholds, 200 min orders, `conversion_rate` / `prepaid` metric names). For another merchant, pass that merchant's prod thresholds and metric names from its `MerchantConfig.v1` — otherwise the baseline comparison is apples-to-pears.

### `viz/` — HTML rendering layer (partial Phase 4 slice)

Self-contained Plotly cards over existing run outputs. Built as a side-slice ahead of the full Phase 4 plan (`docs/superpowers/plans/2026-05-12-mab-v2-phase4-viz.md`) because the user needed the rule×variant rollup visualizations now. The full Phase 4 also covers `archetype_card`, `simulation_card`, the `evaluation/scoring.py` split, `runs/index.csv`, and a `tests/test_smoke.py` — none of those are in this slice. The `merchant_leaderboard_card` is new (not in the Phase 4 plan) and was added because the user explicitly wanted a per-merchant cross-rule view. Three cards + a chart-helper module:

- `viz/_chart_utils.py` — shared Plotly helpers: `bar_with_baseline`, `scatter_tradeoff`, `heatmap_27cells` (3×9 signal-state grid), `decision_parity_table` (HTML table), `figure_to_html_chunk`, `wrap_html` (page wrapper with embedded Plotly via CDN), `headline_block` (top-of-card KPIs).
- `viz/rule_eval_card.py:render_rule_eval_card(rule_run_dir, baseline_run_dir=None)` — per (variant × rule) card. Auto-discovers the variant's V1 baseline if omitted. CLI: `python -m viz.cli.rule_eval_card`.
- `viz/variant_comparison_card.py:render_variant_comparison_card(merchant, rule)` — per-rule across one merchant's variants. Reuses `build_decision_parity` from `scripts/compare_rule_to_baseline.py`. CLI: `python -m viz.cli.variant_comparison_card`.
- `viz/merchant_leaderboard_card.py:render_merchant_leaderboard_card(merchant)` — per-merchant cross-rule leaderboard with its own aggregator (`collect_pair_metrics` + `aggregate_metrics`). CLI: `python -m viz.cli.merchant_leaderboard_card`.
- `viz/variant_rules_card.py:render_variant_rules_card(merchant, variant)` — per-(merchant, variant) cross-rule side-by-side: tradeoff scatter, rules-comparison table with V1-baseline reference row, 27-cell winner table (V1 + rules + ground truth), daily CR + Prepaid time series. CLI: `python -m viz.cli.variant_rules_card`. Writes `runs/<m_lower>/variants/<variant>/variant_rules_card.html`.
- `viz/archetype_card.py:render_archetype_card(archetype_path)` — archetype-vs-source fidelity. Headline (weighted_historical_fraction, low-weight pairs, fitted_from_history), daily volume (empirical 14d series vs fitted Normal μ±σ), funnel rates, 27-cell joint PMF, anchor-action CR heatmap, historical-weight heatmap, provenance table. CLI: `python -m viz.cli.archetype_card`. Writes sibling to the archetype JSON via `shared.paths.archetype_card_path`.
- `viz/simulation_card.py:render_simulation_card(run_dir)` — V1 baseline run vs prod. Headline with PASS/FAIL badge, overall + per-arm + 27-cell ΔCR heatmap + ΔCR histogram + decision-parity table. Reads `comparison_to_prod.csv` from the run dir; falls back to "no comparison data" page if missing. CLI: `python -m viz.cli.simulation_card`.
- `viz/index_card.py:render_index(merchant)` — landing page at `runs/<m_lower>/index.html` linking to every card type for the merchant (archetype, simulation, leaderboard, 3 variant_comparison, N variant_rules, N×3 rule_eval). Discovers the latest of each via `RUN_NAME_PATTERN`. Missing cards are listed with the exact CLI to generate them. CLI: `python -m viz.cli.index`.
- `viz/dashboard.py:render_dashboard(merchant)` — **the curated walkthrough**, four sections on a single page: (1) Archetype fidelity — daily volume empirical vs fitted + per-cell historical-weight heatmap. (2) Simulation vs Production — overall PASS badge + per-cell ΔCR heatmap + decision-parity summary. (3a) Convergence Similarity by Cell — **HTML table**, rows = 27 cells × cols = `S1 S2 S3 | ground_truth | baseline | hard_stop | traffic_convergence | long_tail_projection`; each cell = the modal action across variants with a `(k/n)` frequency tag, colored match/mismatch/in_progress. (3b) Performance vs V1 — projected ΔCR_pp per (rule × variant) + mean days-to-terminate, **plus a per-merchant "Rule rank by size" matrix** (`_rule_rank_matrix_html`): 7 strategies (6 rules + `v1_baseline`) × sizes, fractionally ranked by Day-91 Δ{Opt} within each size (V1's sufficing guardrail is enforced in the rank — a sufficing-breaching optimising win is clamped to ≤0pp so it can't beat `v1_baseline`). The **mean rank** column shows the per-size decomposition under the average (e.g. `1.33 (small=1 · native=1 · large=2)`) so a fractional mean rank is self-explaining — V1 leaves rank 1 only via a tie (rank 1.5 at a size) or a clamped rule overtaking on raw Δ. A trailing "overlap with V1" column = fraction of converged cells where the rule's winner matched baseline's. CLI: `python -m viz.cli.dashboard`. Writes stable `runs/<m_lower>/dashboard.html` + timestamped archive `runs/<m_lower>/dashboards/<date>_run_<NN>/dashboard.html`. **Open this first.**
- `viz/tests/` — 1 chart-utils smoke file + 1 test per card (6 cards × 1 = 6 test files). End-to-end render assertions skipif their fixture data is absent.

All cards read from `runs/variants/<m_lower>/...` (the current on-disk path; `cfg.variant_runs_dir` returns the future-layout `runs/<m>/variants/...` which is not where variant data lives today). Phase 3/4 of the compartmentalization plan will move the runs and update this accordingly.

### `archetype_lab/variants.py` — Alternate-behavior archetypes (swap-based)

- `make_variant(base, winner_per_cell) → Archetype`. Synthesizes a variant whose volume profile, funnel rates, joint cell PMF, signal marginals, and merchant-wide action truth all carry over from `base`; only the per-(cell, action) `signal_action_truth` is rebuilt by **swapping** CR + prepaid between the cell's top-CR arm in `base` and the spec's chosen winner. **No synthetic uplift is applied** — total CR mass per cell is preserved; we just permute which arm holds which value. In cells where the spec winner already equals the base's top-CR arm, the cell's per-arm `signal_action_truth` is copied from `base` verbatim. `historical_weight = 0` on every pair (the values come from real observation but the assignment is synthetic). Provenance gains `variant_of`, `variant_winner_per_cell`, `variant_n_flipped_cells`, `variant_flipped_cells`, and `fitted_from_history=False`.
- This is the research instrument for m·n test beds: m base merchants × n behavior variants. **No variant JSONs are checked in.** The gate to generating any: aggregate fidelity tests in `archetype_lab/tests/test_sanity.py` green for the corresponding base merchant.

## Recipes

### Onboard a new merchant (end-to-end)

The full pipeline from raw CSVs to a populated dashboard. No Python edits required; `data/<MERCHANT>/config.json` is the only per-merchant authored file.

**0. Drop in the source files.**

```
data/<MERCHANT>/
├── signals.csv      per-request log; must have columns `created_at` and `ltv_processed`
├── experiment.csv   prod day-on-day per (date, cell, arm); columns date, signals_json, actions_json, requests, orders, prepaid_orders
├── spg.csv          Day-1 grid (27 cells × 4 treatment arms = 108 rows)
└── config.json      see schema below
```

`config.json` schema (copy `data/TMC/config.json` as a template):

```json
{
  "merchant_id": 35428,
  "merchant_name": "Bla Bli Blu",
  "flag_meanings": {"S1": "...", "S2": "...", "S3": "...", "A1": "...", "A2": "..."},
  "experiment_start_date": "2026-03-20",
  "experiment_end_date":   "2026-04-13",
  "v1_config": {
    "optimizing_metric": "conversion_rate", "sufficing_metric": "prepaid",
    "optimizing_threshold": 0.01, "sufficing_threshold": 0.015,
    "min_orders_for_convergence": 200, "control_population_percentage": 0.2
  }
}
```

Thresholds in `v1_config` are stored as **fractions** (0.01 = 1pp), not percentages.

**1. Fit the archetype.**

```bash
python -m archetype_lab.cli.fit --merchant <MERCHANT> --name base
```

Writes `archetype_lab/archetypes/<merchant_lower>/base.json`. Inspect the printed `fidelity` block: `weighted_historical_fraction` should be near 1.0; `low-weight pairs` should be a small handful out of 135. Note the printed `daily_total mean` — that's the merchant's native μ, what `--size native` simulates.

**2. Baseline run + sim-vs-prod auto-comparison.**

```bash
python scripts/run_baseline.py --merchant <MERCHANT>
# defaults: --size native (no rescaling), --max-days 90, --seed 42
```

Writes `runs/<merchant_lower>/base/baseline/<date>_run_<NN>/{day_on_day,daily_summary,final_grid,meta,mab_optimizer.log}.{csv,json}` plus the auto-comparison `comparison_to_prod.{csv,md}`. Stdout ends in a `PASS — overall X/6 …` and `DECISION PARITY — converged in both: Y/27 …` summary — the per-merchant fidelity gate (TMC's `archetype_lab/tests/test_sanity.py` is TMC-hardcoded; for a new merchant the auto-comparison *is* the gate).

**3. Variants — design then materialize.**

```bash
python -m archetype_lab.cli.design_variants --merchant <MERCHANT>
#   writes data/<MERCHANT>/variants_spec.json + variant_winners_grid.csv (6 entries)

python -m archetype_lab.cli.make_variants --merchant <MERCHANT> --force
#   writes archetype_lab/archetypes/<merchant_lower>/variants/{baseline_projected, variant_1_diff2, … variant_5_diff10}.json
```

**4. Run variants × every convergence rule.** Each call below loops over all 6 variants for one strategy. Dispatch them in parallel (background shell jobs or `superpowers:dispatching-parallel-agents`); collectively this is the slowest step (the no-rule baseline batch is the longest because nothing terminates early).

```bash
# baseline (V1 only, no rule)
python scripts/run_variants.py --merchant <MERCHANT>
# 6 rules
for rule in hard_stop hard_stop_15d hard_stop_7d hard_stop_3d traffic_convergence long_tail_projection; do
  python scripts/run_variants.py --merchant <MERCHANT> --rule "$rule"
done
```

Each run lands at `runs/<merchant_lower>/variants/<variant>/[<rule>/]<date>_run_<NN>/`.

**5. (Optional) repeat steps 2 + 4 at non-native sizes.** Pass `--size small` (target 1,000 req/day) and `--size large` (target 10,000 req/day) to compare merchant behavior at standardized scale. `medium` (6,500) also exists but is rarely useful — leave it alone unless you have a reason. Sized runs land under `runs/<merchant_lower>/sizes/<size>/...`.

**6. Generate the dashboard's summary CSVs.** `run_variants.py` writes per-run outputs but **not** the cross-rule aggregates the dashboard expects. Run these once per size:

```bash
python scripts/convergence_similarity.py --merchant <MERCHANT>   # native
python scripts/net_outcome.py            --merchant <MERCHANT>   # native
# for each sized sweep you ran:
python scripts/convergence_similarity.py --merchant <MERCHANT> --size small
python scripts/net_outcome.py            --merchant <MERCHANT> --size small
python scripts/convergence_similarity.py --merchant <MERCHANT> --size large
python scripts/net_outcome.py            --merchant <MERCHANT> --size large
```

Writes `runs/<merchant_lower>[/sizes/<size>]/variants/_summary/<ts>/{convergence_similarity,net_outcome}.{csv,md}`. **Without this step, the dashboard's Section 3 (Convergence Similarity by Cell + Performance vs V1) renders empty.**

**What `net_outcome.csv` measures (the Day-91 ranking metric, post 2026-05-26):**

Per (variant × strategy), each row reports the strategy's picks evaluated against **V1 baseline's own day-91 `final_grid`** — same reference for every strategy. For each cell, the strategy's pick is run through V1's threshold rule on baseline's grid: if `(pick_opt − control_opt) ≥ optimizing_threshold` AND `(pick_suf − control_suf) ≥ −sufficing_threshold`, use the pick's CR/Prepaid; otherwise V1 wouldn't ship → fall back to control's CR/Prepaid. Traffic-weighted by `joint_cell_pmf`.

Because V1 baseline's own pick is argmax of threshold-passers on its own grid, V1 baseline's effective CR ≡ its actual pick's CR — and no other strategy's effective CR can exceed it. **V1 baseline = structural ceiling; ΔOpt ≤ 0 for every rule by construction.**

Columns are semantically named (not role-named), so cross-merchant aggregation works for any optimising metric:
- `proj_CR%` / `proj_Prepaid%` — day-91 conversion-rate and prepaid-rate of the strategy's effective picks
- `ΔCR_pp` / `ΔPrepaid_pp` — vs V1 baseline (same grid, same V1-verdict filter)
- `gap_vs_baseline_pp` — pmf-weighted positive gap in the merchant's *optimising* metric (= -ΔOpt for that merchant; always ≥ 0)
- `termination_day` — day V1 declared `status="completed"` (null when the rule never converged)

Rank by `Δ{Opt}_pp` (= `ΔCR_pp` for CR-optimising merchants like TMC/Plumgoodness/BLABLIBLU; `ΔPrepaid_pp` for Portronics). Speed is a separate axis, reported via `termination_day`. Realized cum-CR over the 90-day window is *not* in this file — it would bake in exploration cost, which is deliberately excluded.

**7. Render the dashboard.**

```bash
python -m viz.cli.dashboard --merchant <MERCHANT>
# stable:  runs/<merchant_lower>/dashboard.html
# archive: runs/<merchant_lower>/dashboards/<date>_run_<NN>/dashboard.html
```

Open the stable path. The size toggle in Section 3 picks up whichever sizes have summary CSVs on disk.

### Size scaling — what `--size` actually does

`shared/sizes.py` ships four labels; the size multiplies `daily_total_requests` (μ + σ proportionally), preserving CV. Everything else (cell PMF, signal-action truth, funnel rates) is untouched.

| label   | target μ (req/day) | factor             |
|---------|-------------------:|--------------------|
| `native` (default) | merchant's fitted μ | 1.0 |
| `small`  | 1,000  | 1000 / μ_native |
| `medium` | 6,500  | 6500 / μ_native |
| `large`  | 10,000 | 10000 / μ_native |

**Tiers are absolute, not relative-to-native.** TMC's μ ≈ 6,447 happens to land at `medium`, which is why the pre-`native` default ran fine for TMC. BLABLIBLU's μ ≈ 3,131 made `medium` a 2.08× upscale — the source of an early-session fidelity blow-up.

### Fit a merchant archetype

```bash
python -m archetype_lab.cli.fit --merchant TMC --name base
# optional: --prior-strength <float>  (default 0)
```

Reads `data/<merchant>/{signals,experiment}.csv` + `config.json`, writes `archetype_lab/archetypes/<merchant_lower>/<name>.json` (the `--name` defaults to `base`), prints the fidelity summary. Multiple archetypes per merchant coexist (e.g., `base`, `base_no_shrinkage`) under `archetype_lab/archetypes/<merchant_lower>/`.

### Run a baseline simulation against V1 (auto-compares vs prod)

```bash
python scripts/run_baseline.py --merchant TMC
# optional: --max-days, --seed, --archetype, --spg, --optimizing-threshold,
#           --sufficing-threshold, --start-date, --no-compare
```

Loads the default `archetype_lab/archetypes/<merchant_lower>/base.json`, runs `run_simulation` with the merchant's V1 config from `data/<merchant>/config.json`, persists outputs to `runs/<merchant_lower>/base/baseline/<date>_run_<NN>/`: `day_on_day.csv`, `daily_summary.csv`, `final_grid.csv`, `meta.json`, `mab_optimizer.log`. **Then automatically compares to prod day-on-day** and writes `comparison_to_prod.csv` + `.md` into the same run dir. Stdout shows: overall + per-arm + per-(cell, arm) summary + **decision parity (per-cell V1 outcomes: prod vs sim)**, plus a two-line PASS / DECISION PARITY summary. (Phase 4 will split this into `evaluation/scoring.py` + `viz/simulation_card.py` writing `scoring.json` + `simulation_card.html`.)

### Verify an archetype against its source merchant

```bash
pytest archetype_lab/tests/test_sanity.py -v
```

Aggregate-window fidelity (CR ±2pp, prepaid ±2pp, cell-distribution L1 < 0.05, top-N pairs ±3pp, funnel volumes ±10%) plus a daily-CR variance-signature ratio bracket. Skipped automatically for archetypes whose `provenance.fitted_from_history` is False (library-synthesized merchants, variants). Reads the merchant data via `tests/conftest.py:tmc_config` → `load_merchant_config("TMC", REPO)`.

### Compare a simulator run to the prod day-on-day file

```bash
python scripts/compare_to_prod.py --merchant TMC
# uses the most recent runs/<merchant_lower>/<date>_run_<NN>/ unless --run-dir is passed
```

**Both sides are truncated to the merchant's `experiment_end_date`** (config-driven) before comparing — so an N-day sim against a 15-day prod window measures the same 15 days on both sides, not 15 days of prod vs N days of sim. Without that truncation, `control_traffic_share` failed for any sim run longer than the prod window because extra sim days let V1 converge more cells to control.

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

# 2. Design a graded ladder of variants from prod data + write spec + visualization grid:
python -m archetype_lab.cli.design_variants --merchant TMC
#    writes data/TMC/variants_spec.json
#    writes data/TMC/variant_winners_grid.csv (27 rows × 6 variant columns)

# 3. Materialize variant archetypes from the spec (swap-based; no uplift):
python -m archetype_lab.cli.make_variants --merchant TMC --force
#    writes archetype_lab/archetypes/tmc/variants/<name>.json for each entry
```

**`design_variants.py` produces a graded difficulty ladder.** It reads the merchant's prod day-on-day file, computes per-(cell, action) orders + CR over the experiment window, picks a per-cell "honest baseline" winner (highest-CR arm gated by `K = min_orders_for_convergence`, with merchant-wide-best fallback for sparse cells), and produces a 6-entry ladder:

| variant | flipped cells vs baseline |
|---|---|
| `baseline_projected` | 0 (the V0 reference) |
| `variant_1_diff2` | 2 |
| `variant_2_diff4` | 3 |
| `variant_3_diff6` | 6 |
| `variant_4_diff8` | 8 |
| `variant_5_diff10` | 10 |

`V1 ⊂ V2 ⊂ V3 ⊂ V4 ⊂ V5` by construction — each level is a prefix of the same V5 flip sequence (stratified across 3 volume tiers, deterministic seed; alternates assigned by global round-robin so the 4 treatment arms spread across the 10 flips). The resulting `variant_winners_grid.csv` is the human-readable view: 27 rows, columns `S1,S2,S3, cell_total_requests, cell_total_orders, cell_min_arm_orders, qualifying_arm_count, projection_source, baseline_winner_cr, baseline_winner_orders, V0_baseline, V1_diff2, V2_diff4, V3_diff6, V4_diff8, V5_diff10, flipped_in`. `projection_source = merchant_wide_fallback` flags cells where no arm met the K-gate — for TMC, that's 24/27 cells, so the baseline column is mostly fallback. To re-grade the ladder, edit `VARIANT_DIFF_COUNTS` / `STRATIFICATION_SEED` at the top of `archetype_lab/cli/design_variants.py` and re-run.

Spec format (machine-readable, hand-editable if you prefer):

```json
{
  "variants": [
    {"name": "X", "winner": [1, 1]},
    {"name": "Y", "winners": {"L,L,L": [0, 1], "*": [1, 0]}},
    {"name": "Z", "winners": {"L,L,L": ["control","control"], "...": []}}
  ]
}
```

- `winner: [a1, a2]` — uniform shorthand: every cell gets this winner.
- `winners: {...}` — per-cell map keyed `"S1,S2,S3"`; `"*"` is the default for unlisted cells.
- Treatment arms: `[0|1, 0|1]`. Control: `["control", "control"]`.
- **No `lift_pp` field.** The variant generator is swap-based: in cells where the spec winner differs from the base's top-CR arm, it swaps their CR + prepaid (preserving total CR mass per cell); other cells copy from base verbatim.

**Variants are gated.** Neither `design_variants.py` nor `make_variants.py` enforces sanity-test pass — the user is responsible for running `pytest archetype_lab/tests/test_sanity.py` and confirming green before generating variants. Otherwise downstream "rule X converges in N days" claims rest on an unverified simulator.

### Run a variant through V1 (no prod comparison)

```bash
python scripts/run_variants.py --merchant TMC                                  # all variants in archetype_lab/archetypes/tmc/variants/
python scripts/run_variants.py --merchant TMC --variant baseline_projected
# optional: --max-days, --seed, --start-date, --rule, --sufficing-threshold
```

Per-variant output: `runs/<merchant_lower>/variants/<variant_name>/<date>_run_<NN>/{day_on_day,daily_summary,final_grid,meta,mab_optimizer.log}`. With `--rule <name>` output goes one level deeper under `<variant>/<rule>/<date>_run_<NN>/`. **No `comparison_to_prod` step** — variants are synthetic, the variant's own `provenance.variant_winner_per_cell` + `provenance.variant_flipped_cells` are the ground truth for downstream convergence-rule scoring.

`--sufficing-threshold` defaults to the merchant's prod V1 `sufficing_threshold`, so the baseline column reflects today's actual V1 behavior on the variant. Pass an explicit value (e.g. `--sufficing-threshold -1.0` to fully bypass) to relax the sufficing gate when isolating CR-only behavior.

### Visualize convergence-rule results (HTML cards)

The `viz/` package renders self-contained HTML cards over the existing CSV/MD outputs — Plotly via CDN, no extra build step, no install (plotly is already importable). All three cards read the same per-(variant × rule) data and answer one of three questions.

```bash
# A. Per (variant × rule) — drill-down into one run
python -m viz.cli.rule_eval_card --merchant TMC --variant baseline_projected --rule hard_stop
# writes runs/variants/<m_lower>/<variant>/<rule>/<latest_ts>/rule_eval_card.html
# sections: headline (ΔCR/ΔPrepaid vs variant baseline), daily CR+Prepaid time series,
#   27-cell parity heatmap (rule winner vs V1-baseline winner), per-arm bars, parity table

# B. Per rule across one merchant's variants — speed×CR trade-off fan-out
python -m viz.cli.variant_comparison_card --merchant TMC --rule hard_stop
# writes runs/variants/<m_lower>/_summary/<ts>/variant_comparison_card_<rule>.html
# headline scatter: x=days_to_convergence, y=ΔCR_pp, color=ΔPrepaid_pp, one point per variant.
# Then per-variant aggregate bars + parity-rate bars + mini 27-cell parity heatmaps.

# C. Per merchant across all rules — the leaderboard
python -m viz.cli.merchant_leaderboard_card --merchant TMC
# writes runs/variants/<m_lower>/_summary/<ts>/merchant_leaderboard_card.html
# leaderboard table (rules × stats), rule-level tradeoff scatter, rules×variants ΔCR heatmap.

# D. Per merchant-variant — all rules side-by-side for ONE (merchant, variant)
python -m viz.cli.variant_rules_card --merchant TMC --variant baseline_projected
# writes runs/variants/<m_lower>/<variant>/variant_rules_card.html
# rules-comparison table with V1-baseline reference row, tradeoff scatter,
#   27-cell winner table (V1 + each rule + ground truth, mismatches highlighted),
#   daily CR + Prepaid time series with all runs overlaid.
```

All three cards: ground truth and decision-parity math come from `scripts/compare_rule_to_baseline.py`; aggregate CR/Prepaid math comes from `scripts/rule_performance.py:_aggregate`. The shared Plotly helpers live in `viz/_chart_utils.py`. **Cross-merchant rollup** (rule R across multiple merchants) is not built — blocked on having more than TMC onboarded.

## V1 reference

V1 lives at `../MAB_prod/mab_production_code_redesigned.py`, **read-only**. Three public methods on `MABOptimizer`:

1. `initialise_mab_state(...)` — builds the per-arm grid from a network SPG DataFrame.
2. `update_arm(experiment_state, metrics_df, optimizing_threshold, sufficing_threshold)` → `(new_state, results_dict)`. Daily ingest: accumulates per-arm requests/orders, eliminates arms failing thresholds, redistributes traffic, sets `state['status']`.
3. `get_experiment_info(state, info_type)` — read-only summary/best-actions/production queries.

Convergence (per signal group) requires: all candidate arms with enough samples meet `orders ≥ min_orders_for_convergence` AND control ≥ same threshold. V1 then **eliminates** any treatment arm that either (a) fails the optimizing check `treatment_opt − control_opt ≥ +optimizing_threshold` or (b) fails the sufficing **guardrail** `treatment_suf − control_suf ≥ −sufficing_threshold` (i.e. treatment is killed only if its sufficing metric *drops* by more than the threshold). Among the surviving non-control arms that pass both checks vs control, V1 picks the highest-optimizing arm as the winner. If no treatment survives, V1 ships control-only. The whole experiment is marked `status="completed"` when *all* signal groups have decided. Source: `../MAB_prod/mab_production_code_redesigned.py:1794` (elimination), `:1844` (single-arm convergence), `:1869` (multi-arm convergence).

**TMC's prod V1 config** (the one this repo's defaults match), recorded in `data/TMC/config.json`: `optimizing_metric="conversion_rate"`, `sufficing_metric="prepaid"`, `optimizing_threshold=1pp` (= 0.01), `sufficing_threshold=1.5pp` (= 0.015), `min_orders_for_convergence=200`, `control_population_percentage=0.2`. Other merchants will have different settings — record them in `data/<merchant>/config.json` and the scripts pick them up automatically. CLI flags on `run_baseline.py` (e.g. `--optimizing-threshold`) are still available for one-off overrides.

### Sufficing-metric semantics

V1 (and `simulator/rules/base.py:evaluate_v1_decision`) both use **guardrail** sufficing semantics: a treatment is killed *only if* its sufficing metric drops by more than `sufficing_threshold` below control (`treatment − control < −sufficing_threshold`). Equal-or-better passes; small drops within the guardrail pass. Inline comments at `../MAB_prod/mab_production_code_redesigned.py:1796`, `:1846`, `:1873` confirm this is the intended behavior.

This was not always the case. A prior implementation used positive-improvement semantics (`treatment − control ≥ +sufficing_threshold`), which on TMC eliminated every treatment because prepaid is ~99% flat across arms (no treatment could clear a +1.5pp positive bar). V1 has since been updated; both V1 and the rules module now agree on guardrail. CLAUDE.md history may still surface that older framing.

**Knock-on for variant runs.** The swap-based variant generator (`archetype_lab/variants.py`) permutes CR + prepaid between arms; it does not introduce per-arm prepaid heterogeneity. Variant prepaid stays near-flat. Under guardrail sufficing with the merchant's prod threshold (1.5pp for TMC), this passes trivially → V1 finds CR-based winners. Under a *stricter* threshold like `sufficing_threshold=0.0`, the sufficing check requires `treatment_prepaid ≥ control_prepaid` exactly, which sampling noise breaks ~50% of the time → V1 ends up shipping control. If the variant baseline column is unexpectedly full of `control,control`, check that `--sufficing-threshold` on the variant run wasn't tightened below the merchant's prod value.

We don't modify V1 — the whole point of running V2 against the same V1 is so that any V2 wins are apples-to-apples.

### V1 grid column names — the cum vs day gotcha

V1's experiment grid has **two distinct metric columns**:

- **Uppercase `CR` / `Prepaid`** — cumulative rates, maintained by V1's `update_arm` each day. Source of truth for "what's this arm's running CR / prepaid-rate?" Populated throughout the run; visible in `final_grid.csv`.
- **Lowercase `conversion_rate` / `prepaid`** — the day's input rates from `metrics_df`. V1 reads them in, accumulates, then leaves them transient. In `state["grid"]` mid-run they're 0 between updates; in `final_grid.csv` they're 0 at run end.

The merchant config's `optimizing_metric="conversion_rate"` / `sufficing_metric="prepaid"` (lowercase) is the correct name for daily input but a **foot-gun for reading cumulative rates from the grid**. The convergence rules and offline projection layer all use V1's threshold rule (`evaluate_v1_decision`) which reads from the configured metric column — if the caller hands it the grid directly without bridging, it reads 0 from the lowercase column → no treatment ever beats control by 1pp → ships `("control", "control")`.

**The bridge:** `simulator.rules.base.coalesce_cum_rates(df, optimizing_metric=..., sufficing_metric=...)` writes uppercase cum-rate values into the corresponding lowercase column, idempotently (no-op if lowercase already has non-zero values). Called in `hard_stop.apply`, `traffic_convergence.apply`, `scripts/compare_rule_to_baseline._terminal_state_from_final_grid`, and `scripts/net_outcome._load_baseline_grid_lookup`. `long_tail_projection` doesn't need it — its `_aggregate_per_arm` recomputes rates from cum-counts before the threshold call.

**Mapping is by metric NAME, not role** (fixed 2026-05-26 — prior version was role-based and corrupted Portronics): `conversion_rate` ← uppercase `CR`, `prepaid` ← uppercase `Prepaid`. So for a merchant with `optimizing_metric="prepaid"` (Portronics), the lowercase `prepaid` column correctly receives the prepaid cum-rate values, not CR's. The fallback "compute from cum counts" branch also keys on the metric name (`prepaid` → `prepaid_orders / orders`; everything else → `orders / requests`).

Diagnostic: if every variant + every rule + every cell projects to `("control","control")` in `convergence_similarity.csv` / `net_outcome.csv`, the threshold rule is reading 0 from a stale column. Check that the rule's call site uses `coalesce_cum_rates` before `evaluate_v1_decision`. For a Portronics-like merchant (non-CR optimising), also confirm `coalesce_cum_rates` was called from a version where the mapping is metric-name-based (post 2026-05-26).

## Glossary

- **Signal** — one of the per-request features V1 buckets on (S1=high_aov, S2=prepaid_perc, S3=model_risk). Each takes a value in `{L, M, H}`.
- **Action** — one of the per-request choices V1 makes. Two action positions (A1=show_method_pricing, A2=show_upi_preferred_panel), each `{0, 1}` for treatment plus the literal `('control', 'control')` arm. 4 treatment combos + 1 control = 5 arms.
- **Cell** — a signal-state tuple `(S1, S2, S3)`. 27 cells total.
- **Signal-action (pair)** — a `(Cell, Action)` pair. 27 cells × 5 arms = 135 pairs in TMC's grid. The thing whose CR + prepaid_rate is the load-bearing per-pair quantity.
- **Archetype** — a per-merchant fitted bundle of distributional parameters (volume, funnel, cell PMF, signal-action truth, merchant-wide truth). What the simulator draws from each day.
- **Variant** — a synthetic alternate-behavior archetype built on top of one merchant's volume/structure profile, with a chosen winner per cell + a CR lift. Used to manufacture m·n test beds for convergence-rule research.
- **historical_weight** — `n_requests / (n_requests + prior_strength)` for a (cell, action). At default `prior_strength=0`: 1.0 for any observed pair, 0.0 for n=0 fallback to merchant-wide. With shrinkage enabled: continuous between 0 and 1.

## Conventions

- **Skills + hooks contract.** Three-layer skill enforcement is active (SessionStart preamble, UserPromptSubmit router, PreToolUse bouncer in dry mode). When the router suggests a skill, you MUST invoke it or emit `skipping <name> because <reason>` before any `Edit | Write | Bash | Agent` call. Full architecture, current rollout state, known limitations, and operating procedures live in [`.claude/SKILLS_CONTRACT.md`](.claude/SKILLS_CONTRACT.md). Read it once at the start of any session that will touch hooks, router rules, or skill descriptions.
- **V1 is read-only.** All V2 changes are additive in this workspace.
- **Baseline first.** Every experiment reports against a V1 baseline run.
- **Predict before you run.** The `mab-deep-think` skill formalizes this — write down expected simulator outcome before executing.
- **Reviewers, not rubber stamps.** When dispatching `lead-ds-critic`, `logic-reviewer`, `explainability-reviewer`, or `simulator-design-reviewer`, give them enough context (paths, what changed, what the claim is) to disagree usefully.
- **Auditable fidelity.** Every (cell, action) pair carries `historical_weight ∈ [0, 1]`. At the default no-shrinkage setting it's binary (1.0 = observed, 0.0 = fallback). Inspect via `archetype.fidelity_summary()`.
- **Variants are gated.** No variant archetype JSONs land on disk until baseline fidelity is green.
- **Prod-config parity is mandatory.** The simulator's V1 thresholds and metric names must match the merchant's actual prod V1 config; otherwise the baseline comparison is apples-to-pears. Pass overrides via `run_simulation` (or `--optimizing-threshold` / `--sufficing-threshold` on the CLI) when simulating a merchant whose prod settings differ from TMC's.
- **Cross-merchant aggregation deferred.** The signal library / Branch-B (synthesize an unknown merchant from a library of known ones) was removed because the current research goal is testing convergence rules on variants of merchants we *do* have data for. Re-add when we need to cold-start an unknown merchant.
