# MAB_V2 — Codebase Walkthrough

> A reader's guide to the `faster_convergence/` workspace. Open in Obsidian — every diagram is Mermaid.

---

## 1. The problem in one paragraph

GoKwik's production MAB optimizer (`MAB_prod/`, here called **V1**) routes each checkout request through a 27-cell signal grid × 5-arm treatment grid and tries to identify, per cell, the arm with the highest **conversion rate (CR)** that doesn't tank the **prepaid rate**. The decision rule waits until each cell has ≥200 orders and a treatment beats control by ≥1pp CR without dropping >1.5pp on prepaid. For long-tail cells with little traffic, this takes **100+ days**.

MAB_V2 is an offline lab that wraps V1 (read-only), drives it with **synthetic-but-merchant-faithful** data for 90 days, and measures whether candidate **convergence-acceleration rules** can stop the experiment earlier with minimal loss in CR.

---

## 2. End-to-end pipeline (the picture to keep in your head)

```mermaid
flowchart LR
    %% Inputs
    subgraph IN["data/&lt;MERCHANT&gt;/  (per-merchant inputs)"]
        S[signals.csv<br/>per-request log]
        E[experiment.csv<br/>prod day-on-day]
        G[spg.csv<br/>Day-1 grid<br/>27 cells × 4 arms]
        C[config.json<br/>V1 thresholds, metric names,<br/>experiment dates]
    end

    %% Stage 1 — fit
    F[archetype_lab.fitting<br/>fit_archetype]
    A[(Archetype JSON<br/>volume Normal, funnel Normals,<br/>27-cell PMF, 135 signal-action CR/Prepaid)]

    %% Stage 2 — variants
    DV[archetype_lab.cli.design_variants<br/>graded difficulty ladder<br/>0,2,3,6,8,10 flipped cells]
    MV[archetype_lab.variants.make_variant<br/>swap CR+Prepaid between<br/>base winner ↔ flipped winner]
    V[(6 Variant Archetypes<br/>baseline_projected ⊂ V1 ⊂ … ⊂ V5)]

    %% Stage 3 — simulate
    GEN[archetype_lab.generator<br/>SimulatorGenerator.step<br/>5-layer day]
    R[simulator.runner.run_simulation<br/>day-by-day loop]
    V1[MAB_prod.MABOptimizer<br/>update_arm  ← READ-ONLY]
    RL{{Convergence rule?}}
    RULES[/HardStop &#123;30,15,7,3&#125;<br/>TrafficConvergence<br/>LongTailProjection/]

    %% Stage 4 — outputs
    RUN[(runs/&lt;m&gt;/.../&lt;date&gt;_run_&lt;NN&gt;/<br/>day_on_day.csv<br/>daily_summary.csv<br/>final_grid.csv<br/>meta.json)]

    %% Stage 5 — aggregate
    AGG1[scripts.convergence_similarity<br/>per-cell decision matrix]
    AGG2[scripts.net_outcome<br/>Day-91 ΔOpt on V1's grid]
    AGG3[scripts.rule_performance<br/>realized CR/Prepaid in-window]
    AGG4[scripts.compare_rule_to_baseline<br/>parity table]
    SUM[(runs/&lt;m&gt;/.../_summary/&lt;ts&gt;/<br/>convergence_similarity.csv<br/>net_outcome.csv<br/>…)]

    %% Stage 6 — viz
    DASH[viz.dashboard<br/>4-section curated page]
    HTML[(runs/&lt;m&gt;/dashboard.html)]

    S --> F
    E --> F
    C --> F
    F --> A
    A --> DV --> MV --> V
    A --> GEN
    V --> GEN
    GEN --> R
    G --> R
    C --> R
    R --> V1
    V1 --> RL
    RL -- yes --> RULES
    RULES --> R
    R --> RUN
    RUN --> AGG1
    RUN --> AGG2
    RUN --> AGG3
    RUN --> AGG4
    AGG1 --> SUM
    AGG2 --> SUM
    AGG3 --> SUM
    AGG4 --> SUM
    SUM --> DASH --> HTML
```

**Read it like this:** real merchant CSVs → fitted Archetype JSON → 6 variant archetypes (a difficulty ladder) → each variant is simulated 7× (once with no rule, once per rule) → cross-strategy aggregators score every run on Day-91 ΔOpt vs the V1 baseline → dashboard.

---

## 3. Directory map

```
faster_convergence/
├── shared/              # cross-cutting: schemas, paths, sizes
│   ├── archetype_schema.py     ← Archetype dataclass + persistence
│   ├── merchant_config.py      ← per-merchant config + V1Config
│   ├── paths.py                ← run-dir naming convention
│   └── sizes.py                ← native / small / medium / large
├── archetype_lab/       # compartment 1: fitting + synthetic data
│   ├── fitting.py              ← CSV → Archetype
│   ├── generator.py            ← Archetype + RNG → one day
│   ├── variants.py             ← swap-based variant synth
│   ├── cli/{fit, design_variants, make_variants}.py
│   └── archetypes/<merchant>/{base.json, variants/*.json}
├── simulator/           # day-by-day driver (Phase-3 → "evaluation/")
│   ├── runner.py               ← run_simulation: V1 + generator + rule
│   └── rules/                  ← convergence rules (all wrap V1)
│       ├── base.py             ← ConvergenceRule ABC, evaluate_v1_decision,
│       │                          coalesce_cum_rates, force_terminate_cell
│       ├── hard_stop.py        ← HardStop @ day N (default 30)
│       ├── traffic_convergence.py    ← fire when ≥70% traffic converged
│       ├── long_tail_projection.py   ← project sparse cells onto signal-marginals
│       └── __init__.py         ← RULE_REGISTRY + 3 stop-day subclasses
├── scripts/             # CLIs + aggregators (Phase-3 → "evaluation/" + "viz/cli/")
│   ├── run_baseline.py         ← 1 baseline run + auto-compare to prod
│   ├── run_variants.py         ← 6 variants × {none, 6 rules}
│   ├── compare_to_prod.py      ← sim vs prod (overall/per-arm/per-cell/decision-parity)
│   ├── compare_rule_to_baseline.py
│   ├── convergence_similarity.py    ← per-cell rule-vs-baseline matrix
│   ├── net_outcome.py          ← Day-91 ΔOpt on V1's grid (the headline)
│   ├── rule_performance.py     ← realized CR within-window
│   ├── variant_comparison.py   ← winners_grid + overall_metrics
│   └── _sweep_sizes.sh         ← convenience for native+small+large fan-out
├── viz/                 # HTML rendering (Plotly-via-CDN; no build step)
│   ├── dashboard.py            ← the curated walkthrough (open this first)
│   ├── _chart_utils.py         ← bar_with_baseline, scatter_tradeoff,
│   │                              heatmap_27cells, decision_parity_table
│   ├── _rank_utils.py
│   ├── archetype_card.py       ← fidelity of synthetic vs real
│   ├── simulation_card.py      ← sim run vs prod
│   ├── rule_eval_card.py       ← drill-down per (variant × rule)
│   ├── variant_comparison_card.py    ← per-rule across variants
│   ├── variant_rules_card.py         ← per-variant across rules
│   ├── merchant_leaderboard_card.py  ← cross-rule for one merchant
│   ├── cross_merchant_dashboard.py
│   ├── measurement_card.py
│   ├── index_card.py           ← landing page
│   └── cli/
├── data/                # per-merchant raw inputs (signals, experiment, spg, config)
│   └── {TMC, BLABLIBLU, PLUMGOODNESS, PORTRONICS}/
├── runs/                # all generated outputs (per merchant)
├── tests/               # 102+ tests (pytest)
└── CLAUDE.md            # the authoritative codebase doc; ground truth for everything
```

---

## 4. What is done — the three building blocks

### 4.1 The Archetype — a per-merchant statistical fingerprint

An **Archetype** is a serializable bundle of distributional parameters fitted from one merchant's two CSVs. It is the *only* thing the synthetic data generator needs.

```mermaid
flowchart TD
    A1[signals.csv<br/>~100k rows] --> B1[Daily totals → Normal&#40;μ,σ&#41;]
    A1 --> B2[Signal-populated rate → Normal&#40;μ,σ&#41;]
    A1 --> B3[Eligible-among-populated rate → Normal&#40;μ,σ&#41;]
    A2[experiment.csv<br/>per date × cell × arm] --> B4[Joint 27-cell PMF<br/>weighted by requests]
    A2 --> B5[Per-arm CR / Prepaid<br/>merchant-wide  &#40;5 entries&#41;]
    A2 --> B6[Per &#40;cell, arm&#41; CR / Prepaid<br/>27 × 5 = 135 entries]
    B6 -. n=0 falls back to .-> B5
    B6 -. optional Beta-Binomial shrinkage<br/>toward merchant-wide .-> B6
    C[config.json<br/>flag_meanings] --> B5
    C --> B6
    B1 & B2 & B3 & B4 & B5 & B6 --> AR[(Archetype JSON<br/>+ provenance:<br/>empirical 14-day series<br/>+ historical_weight ∈ &#091;0,1&#093; per pair)]
```

**Code:** `archetype_lab/fitting.py::fit_archetype`, `shared/archetype_schema.py::Archetype`.

**Important nuance:** by default `prior_strength=0`, so the per-(cell,arm) CR is the merchant's *empirical* observation if `n ≥ 1`, and the *merchant-wide* CR if `n = 0`. Each pair carries a `historical_weight ∈ {0.0, 1.0}` so downstream cards can show *which* parts of the grid are grounded in data and which are fallback.

**Fidelity gate:** `Archetype.fidelity_summary()` returns `weighted_historical_fraction` — should be near 1.0 for a healthy merchant. Plus `archetype_lab/tests/test_sanity.py` aggregates: CR ±2pp, prepaid ±2pp, cell-distribution L1 < 0.05, top-N pairs ±3pp, funnel ±10%, daily-CR variance ratio in bracket.

---

### 4.2 The Generator — one simulated day

Given an Archetype, the generator produces one day of simulated `(S1, S2, S3, A1, A2, requests, orders, prepaid_orders, …)`. Code: `archetype_lab/generator.py::SimulatorGenerator.step`.

```mermaid
flowchart TD
    R1[Layer 1 — Volume<br/>N ~ Normal&#40;μ_daily, σ_daily&#41; clipped ≥ 0]
    R2[Layer 2 — Funnel<br/>populated = N × Normal&#40;μ_pop, σ_pop&#41;<br/>eligible = populated × Normal&#40;μ_elig, σ_elig&#41;]
    R3[Layer 3 — Cell assignment<br/>Multinomial&#40;eligible, joint_cell_pmf&#41;<br/>→ requests per of 27 cells]
    R4[Layer 4 — Action allocation<br/>Within each cell:<br/>Multinomial across 5 arms<br/>using V1's population_percentage<br/>&#40;eliminated arms → 0, share donated to best remaining&#41;]
    R5[Layer 5 — Outcomes<br/>orders ~ Binomial&#40;n, CR_cell,arm&#41;<br/>prepaid ~ Binomial&#40;orders, prepaid_rate_cell,arm&#41;]
    R1 --> R2 --> R3 --> R4 --> R5 --> OUT[(metrics_df<br/>+ audit rows with historical_weight)]
```

Every row in the audit log says whether the (cell, arm) it came from was a real observation or a merchant-wide fallback. This is what lets the post-hoc audit answer "did the rule's win come from a well-grounded cell or a sparse-fallback cell?"

---

### 4.3 The Runner — wiring V1 into the day loop

Code: `simulator/runner.py::run_simulation`. The loop:

```mermaid
flowchart TD
    START([day = 1])
    SETUP[Initialize V1 state from spg.csv<br/>MABOptimizer.initialise_mab_state]
    LOOP{day ≤ max_days?}
    GEN[generator.step → metrics_df]
    UPD[V1.update_arm&#40;state, metrics_df,<br/>opt_threshold, suf_threshold&#41;<br/>→ &#40;new_state, results&#41;]
    RULE{rule is not None?}
    APPLY[rule.apply&#40;state, day, archetype&#41;<br/>may force-terminate cells<br/>via force_terminate_cell&#40;&#41;]
    DONE{status == &#39;completed&#39;?<br/>AND day ≥ eval_horizon?}
    NEXT[day += 1]
    END([return final_state, audit_log,<br/>metrics_history, days_run, status])

    START --> SETUP --> LOOP
    LOOP -- yes --> GEN --> UPD --> RULE
    RULE -- yes --> APPLY --> DONE
    RULE -- no --> DONE
    DONE -- not yet --> NEXT --> LOOP
    DONE -- yes --> END
    LOOP -- no --> END
```

Two critical conventions:

1. **V1 is never modified.** The runner imports `MABOptimizer` from `../MAB_prod/` and calls its three public methods (`initialise_mab_state`, `update_arm`, `get_experiment_info`). All rule behavior is *post-V1* — rules can only *force-terminate* a cell early; they cannot change which arm V1 itself prefers.
2. **`eval_horizon=90` is the convention** (memory: `mab-eval-horizon-90`). Even if V1 declares `completed` on day 25, the runner keeps stepping the generator and accumulating cum-counts until day 90 so the Day-91 ΔOpt comparison has a stable reference grid.

---

## 5. The Variant Ladder — manufacturing a controlled test bed

Real merchants are slow to grade rules against. So we synthesize a **graded difficulty ladder** of "alternate-behavior" merchants from one base archetype.

```mermaid
flowchart LR
    BASE[Archetype: base.json<br/>fitted from merchant data]
    D[archetype_lab.cli.design_variants<br/>1. Compute per-&#40;cell,arm&#41; orders/CR<br/>2. Pick &quot;honest baseline&quot; winner per cell<br/>   &#40;highest-CR arm gated by K=200 orders<br/>   else merchant-wide-best fallback&#41;<br/>3. Stratified flip schedule, alternates round-robin]
    SPEC[(data/&lt;M&gt;/variants_spec.json<br/>+ variant_winners_grid.csv)]
    M[archetype_lab.cli.make_variants<br/>For each spec entry:<br/>swap CR+Prepaid between<br/>base winner ↔ spec winner<br/>NO synthetic uplift]
    V0[V0 = baseline_projected<br/>&#40;0 flips&#41;]
    V1[V1_diff2 &#40;2 flips&#41;]
    V2[V2_diff4 &#40;3 flips&#41;]
    V3[V3_diff6 &#40;6 flips&#41;]
    V4[V4_diff8 &#40;8 flips&#41;]
    V5[V5_diff10 &#40;10 flips&#41;]

    BASE --> D --> SPEC --> M
    M --> V0 & V1 & V2 & V3 & V4 & V5
```

**Key property:** the flips are nested — `V1 ⊂ V2 ⊂ V3 ⊂ V4 ⊂ V5`. Every level is a prefix of the same V5 flip sequence (stratified by volume tier, deterministic seed). So when we observe "rule X handles V2 fine but breaks on V4", we can blame *the two new flips between them* rather than disjoint variant designs.

**Swap, not lift.** `make_variant` permutes which arm holds which `(CR, Prepaid)` pair; the cell's total CR mass is preserved. This means the *ground truth* for a variant is purely structural — there is no merchant claim being made about absolute CR levels, only about *which arm should win*.

---

## 6. The Convergence Rules

All rules subclass `simulator/rules/base.py::ConvergenceRule` and implement `apply(state, day, archetype) -> List[audit]`. The runner calls `rule.apply(...)` after `MABOptimizer.update_arm` each day.

```mermaid
flowchart TB
    subgraph BASE["simulator.rules.base"]
        CR[ConvergenceRule &#40;ABC&#41;<br/>name: str<br/>config&#40;&#41;<br/>apply&#40;state, day, archetype&#41;]
        EVAL[evaluate_v1_decision<br/>applies V1's threshold rule<br/>on cell's grid subset]
        FT[force_terminate_cell<br/>mutates state to mark<br/>signal-group converged]
        COAL[coalesce_cum_rates<br/>bridges uppercase CR/Prepaid<br/>→ lowercase metric columns]
    end

    subgraph HS["hard_stop.py"]
        HSC[HardStop &#40;day N&#41;<br/>day &lt; N: no-op<br/>day = N: terminate all unconverged<br/>via evaluate_v1_decision]
    end

    subgraph HSV["__init__.py subclasses"]
        H30[HardStop &#40;default 30&#41;]
        H15[HardStop15d]
        H7[HardStop7d]
        H3[HardStop3d]
    end

    subgraph TC["traffic_convergence.py"]
        TCC[TrafficConvergenceStop<br/>fires once when<br/>Σpmf&#40;converged cells&#41; ≥ 0.70<br/>then terminates remaining]
    end

    subgraph LT["long_tail_projection.py"]
        LTC[LongTailProjection<br/>fires once when top-N=4<br/>cells &#40;by traffic&#41; all converged<br/>then projects sparse cells<br/>onto best signal-marginal aggregate]
    end

    CR --> HSC
    CR --> TCC
    CR --> LTC
    HSC --> H30 & H15 & H7 & H3
    HSC -. uses .-> EVAL
    TCC -. uses .-> EVAL
    LTC -. uses .-> EVAL
    EVAL -. needs .-> COAL
    HSC -. uses .-> FT
    TCC -. uses .-> FT
    LTC -. uses .-> FT
```

**A trap worth knowing about** (CLAUDE.md §"V1 grid column names"): V1's `update_arm` maintains *cumulative* rates in **uppercase** `CR` / `Prepaid` columns; the **lowercase** `conversion_rate` / `prepaid` columns are the transient day-input that V1 zeroes out after reading. The merchant config refers to metrics by their lowercase names, so any rule that reads cum-rates from the lowercase columns sees 0 → no treatment beats control → ships `(control, control)` for every cell. The bridge is `coalesce_cum_rates`, which must be called inside every rule's `apply` (and in `scripts/net_outcome._load_baseline_grid_lookup`) before `evaluate_v1_decision`.

### Rule mechanisms at a glance

| Rule | When it fires | What it does | Knob |
|---|---|---|---|
| `hard_stop` | day = 30 | Terminate every unconverged cell via V1's threshold rule on cum-stats | stop_day |
| `hard_stop_15d / 7d / 3d` | day = 15 / 7 / 3 | Same, earlier — probes how much "hard_stop wins" is just noisy early data | stop_day |
| `traffic_convergence` | once, when ≥70% of traffic (weighted by `joint_cell_pmf`) sits in already-converged cells | Terminate remaining cells via V1's threshold rule | threshold |
| `long_tail_projection` | once, after the top-4 traffic cells all converged | For each unconverged cell, pool requests/orders across other converged cells that share signal values, pick aggregate with most orders, apply V1's threshold rule on that aggregate | top_n |

Every rule **ships control if no treatment beats both thresholds.** This is V1's own behavior, applied at a different *time* — which is why ΔCR can never exceed V1 baseline's (see §7).

---

## 7. How it is evaluated — the scoring framework

### 7.1 The headline metric: Day-91 ΔOpt on V1 baseline's grid

The crucial subtlety in this whole project. Read carefully.

For every cell `c`, every strategy `s` (including "V1 baseline" itself) ends with a *picked winner* `pick(s, c) ∈ {(A1,A2) treatments, control}`. We want to score that pick in a way that's **comparable across strategies**. The trick:

> Score every strategy's picks on **V1 baseline's own day-91 `final_grid`**.

In other words: even though `hard_stop_7d` ran the simulator differently from `traffic_convergence`, we evaluate *both* of their picks against the same reference distribution — the cum-counts V1 would have accumulated by day 91 on a no-rule baseline run. Then for each cell:

```
if (pick_CR  - control_CR)  ≥ +optimizing_threshold
   AND (pick_Prepaid - control_Prepaid) ≥ -sufficing_threshold:
       effective_CR(s, c) = pick's CR on baseline's grid
else:
       effective_CR(s, c) = control's CR on baseline's grid  ← V1 wouldn't ship the pick
```

Then traffic-weighted by the variant's `joint_cell_pmf`. Code: `scripts/net_outcome.py::project_strategy` (lines 110–178).

**Why this is the right thing:** V1 baseline's own pick is the **argmax** of arms that pass both thresholds on baseline's grid (or control if no arm passes). So no strategy can pick something *better* than V1-baseline-on-baseline's-grid by construction.

```
V1 baseline = structural ceiling.
ΔOpt = strategy_proj_CR − baseline_proj_CR  ≤  0  for every rule.
```

This is the headline anti-feature: rules cannot "look better than V1" through statistical luck. Their value proposition is *speed*: hit a small ΔOpt cost in exchange for a much earlier termination day.

```mermaid
flowchart LR
    BL[V1 baseline run<br/>no rule, 90 days<br/>→ baseline final_grid.csv]
    RR[Rule run<br/>e.g. hard_stop @ day 30<br/>→ rule final_grid.csv]
    PT[Pick per cell:<br/>rule's terminal winner]
    REF[Lookup: pick's CR/Prepaid<br/>ON BASELINE'S grid]
    F{Pass V1's<br/>threshold rule?}
    USE[effective = pick's values]
    CT[effective = control's values]
    AGG[Σ pmf&#40;cell&#41; × effective_CR<br/>→ proj_CR for this strategy]
    DELTA[ΔCR_pp = strategy_proj_CR<br/>− baseline_proj_CR ≤ 0]

    BL --> REF
    RR --> PT --> REF --> F
    F -- yes --> USE
    F -- no --> CT
    USE --> AGG
    CT --> AGG
    AGG --> DELTA
```

**For Portronics**, the optimizing metric is `prepaid` (not `conversion_rate`); the same framework applies, just swap which column is which axis. This is what the "metric NAME, not role" fix on 2026-05-26 corrected.

### 7.2 The secondary metric: speed

`termination_day` — the first day V1 reports `status="completed"` (either naturally or after the rule force-terminated all remaining cells). Lower is better. Reported per (variant × rule); null when the rule never converges.

### 7.3 The fidelity & sanity checks

| Check | File | Pass criterion |
|---|---|---|
| **Aggregate fidelity** | `archetype_lab/tests/test_sanity.py` (TMC-hardcoded) | CR ±2pp, prepaid ±2pp, cell-distribution L1 < 0.05, top-N pairs ±3pp, funnel ±10%, daily-CR variance ratio bracket |
| **Sim vs prod**, decision parity | `scripts/compare_to_prod.py` | Five tables (overall / per-arm / per-cell / per-pair summary / decision-parity) written into every baseline run dir. Pass at ±2pp CR / ±2pp prepaid / ±3pp control share. Decision-parity table is the most important: among the cells that converged in *both* sim and prod, what fraction picked the same arm? |
| **Variant gate** | manual | `archetype_lab/tests/test_sanity.py` green ⇒ ok to materialize variants |

### 7.4 The aggregator CSVs

After running 6 variants × 7 strategies (baseline + 6 rules), four aggregators reduce ~42 run directories into four cross-strategy CSVs under `runs/<m>/[sizes/<size>/]variants/_summary/<ts>/`:

| Script | Output CSV | What each row means |
|---|---|---|
| `convergence_similarity.py` | `convergence_similarity.csv` | One row per (variant × cell). Columns = baseline + each rule; values = winner arm (or `in_progress`). Plus per-variant headline agreement stats. |
| `net_outcome.py` | `net_outcome.csv` | One row per (variant × strategy). Columns: `proj_CR%`, `proj_Prepaid%`, `ΔCR_pp`, `ΔPrepaid_pp`, `gap_vs_baseline_pp`, `termination_day`, `cells_decided`. **The headline ranking metric.** |
| `rule_performance.py` | `rule_performance.csv` | Realized CR/Prepaid aggregated over the *actual* days the rule ran. Different from net_outcome's projection — bakes in exploration cost. |
| `compare_rule_to_baseline.py` | `phase2_results.md` + per-pair `decision_parity_vs_baseline.csv` | Detailed parity tables for drill-down. |

---

## 8. The Dashboard — four-section curated walkthrough

`viz/dashboard.py::render_dashboard(merchant)` builds the page at `runs/<m>/dashboard.html`. The page is one HTML file with a size toggle (small / native / large) that switches between data slices.

```mermaid
flowchart TB
    DSH[viz.dashboard.render_dashboard]

    S1[Section 1 — Archetype fidelity<br/>• Daily volume: empirical 14d vs fitted Normal&#40;μ,σ&#41;<br/>• 27-cell historical-weight heatmap]
    S2[Section 2 — Simulation vs Production<br/>• PASS/FAIL badge<br/>• Per-cell ΔCR heatmap<br/>• Decision-parity summary]
    S3A[Section 3a — Convergence Similarity by Cell<br/>27 rows × baseline + 6 rules<br/>cells colored match / mismatch / in_progress vs baseline winner<br/>k/n frequency tag across variants]
    S3B[Section 3b — Performance vs V1<br/>• Day-91 ΔCR_pp per &#40;rule × variant&#41; — heatmap<br/>• Mean days-to-terminate bar chart<br/>• Rule rank by size matrix<br/>  &#40;7 strategies × sizes, fractional rank;<br/>  mean-rank column shows per-size breakdown&#41;]

    DSH --> S1 --> S2 --> S3A --> S3B

    SRC1[(archetype JSON<br/>+ baseline comparison_to_prod.csv)] --> S1
    SRC2[(latest baseline run<br/>comparison_to_prod.csv)] --> S2
    SRC3[(_summary/&lt;ts&gt;/<br/>convergence_similarity.csv)] --> S3A
    SRC4[(_summary/&lt;ts&gt;/<br/>net_outcome.csv)] --> S3B
```

**Color logic in Section 3a** (`dashboard.py:763–891`):
- 🟩 match — rule's winner = baseline's winner
- 🟥 mismatch — rule's winner ≠ baseline's winner
- ⬜ in_progress — rule (or baseline) hasn't decided
- The baseline column itself is the *reference* and not colored; † marks projected (non-V1-natural) decisions

**Overlap with V1** (memory: `mab-overlap-with-v1-metric`): fraction of converged cells where the rule's winner matches baseline's winner. Replaces an earlier *tautological* win-rate column. Low overlap = rule is making different bets than V1; the ΔOpt column tells you whether those bets paid off.

**Size toggle** (`dashboard.py:113–149`): `[small | native | large]` buttons drive `_szToggle()` JS that shows/hides `<div>` elements tagged with a `data-size` attribute. The default is whichever size's summary CSVs are most recent.

**Reading the "Rule rank by size" matrix** (`dashboard.py:_rule_rank_matrix_html`, 475–737). 7 strategies (6 rules + `v1_baseline`) are fractionally ranked by Day-91 Δ{Opt} *within each size*. Because V1 baseline is the structural ceiling (`rank_pp ≤ 0` for every rule), it should hold rank 1 — but two things move it off:

1. **Ties.** A rule that picks V1's exact winners scores `rank_pp = 0` too, so it ties V1. Pandas `method="average"` then gives both rank `(1+2)/2 = 1.5`.
2. **Averaging across sizes.** The `mean rank` column averages the per-size ranks, so it goes fractional: e.g. `1.33 = (small 1 + native 1 + large 2)/3`.

The mean-rank cell now prints the per-size decomposition inline — `1.33 (small=1 · native=1 · large=2)` — so you can see at a glance which size pulled V1 off rank 1, without opening `net_outcome.csv`. (Edge case: a rule can genuinely outrank V1 at a size only if its baseline run is missing/stale so the day-91 reference grid isn't clean — re-run baseline with `--eval-horizon 90`.)

The other HTML cards (`rule_eval_card`, `variant_comparison_card`, `variant_rules_card`, `merchant_leaderboard_card`, `archetype_card`, `simulation_card`) are drill-downs that the dashboard's index page links to.

---

## 9. Putting it together — a worked example flow

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant CFG as data/&lt;M&gt;/config.json
    participant FIT as archetype_lab.fit
    participant BASE as run_baseline.py
    participant DV as design_variants.py
    participant MV as make_variants.py
    participant RV as run_variants.py
    participant AGG as convergence_similarity<br/>+ net_outcome
    participant DASH as viz.dashboard

    U->>CFG: drop in signals.csv, experiment.csv,<br/>spg.csv, config.json
    U->>FIT: python -m archetype_lab.cli.fit --merchant M
    FIT-->>U: archetype_lab/archetypes/m/base.json<br/>+ fidelity summary
    U->>BASE: python scripts/run_baseline.py --merchant M --eval-horizon 90
    BASE-->>U: runs/m/base/baseline/&lt;ts&gt;/{*.csv, comparison_to_prod.{csv,md}}<br/>PASS X/6 + decision parity Y/27
    U->>DV: python -m archetype_lab.cli.design_variants --merchant M
    DV-->>U: variants_spec.json + variant_winners_grid.csv
    U->>MV: python -m archetype_lab.cli.make_variants --merchant M --force
    MV-->>U: 6 archetype JSONs under archetypes/m/variants/
    U->>RV: run_variants.py × { baseline,  hard_stop{3,7,15,30}d,<br/>traffic_convergence, long_tail_projection }
    RV-->>U: runs/m/variants/&lt;v&gt;/[&lt;rule&gt;/]&lt;ts&gt;/  (42 dirs total)
    U->>AGG: python scripts/convergence_similarity.py + scripts/net_outcome.py
    AGG-->>U: runs/m/variants/_summary/&lt;ts&gt;/{convergence_similarity, net_outcome}.csv
    U->>DASH: python -m viz.cli.dashboard --merchant M
    DASH-->>U: runs/m/dashboard.html  (open in browser)
```

---

## 10. Module dependency map

```mermaid
flowchart LR
    subgraph EXT["external (read-only)"]
        V1[MAB_prod.MABOptimizer]
    end

    subgraph SHARED["shared/"]
        SH1[archetype_schema]
        SH2[merchant_config]
        SH3[paths]
        SH4[sizes]
    end

    subgraph LAB["archetype_lab/"]
        LB1[fitting]
        LB2[generator]
        LB3[variants]
        LBCLI[cli.fit / design_variants / make_variants]
    end

    subgraph SIM["simulator/"]
        SR[runner]
        SRB[rules.base]
        SRH[rules.hard_stop]
        SRT[rules.traffic_convergence]
        SRL[rules.long_tail_projection]
    end

    subgraph SCR["scripts/"]
        SC1[run_baseline]
        SC2[run_variants]
        SC3[compare_to_prod]
        SC4[compare_rule_to_baseline]
        SC5[convergence_similarity]
        SC6[net_outcome]
        SC7[rule_performance]
    end

    subgraph VIZ["viz/"]
        VZ1[dashboard]
        VZ2[_chart_utils]
        VZ3[card modules]
    end

    SH1 --> LB1 & LB2 & LB3 & SR
    SH2 --> SC1 & SC2 & SC5 & SC6 & VZ1
    SH3 --> SC1 & SC2 & VZ1
    SH4 --> SC1 & SC2
    LB1 --> LBCLI
    LB2 --> SR
    LB3 --> LBCLI
    SRB --> SRH & SRT & SRL
    SRH & SRT & SRL --> SR
    V1 --> SR
    SR --> SC1 & SC2
    SC2 --> SC5 & SC6 & SC7
    SC1 --> SC3
    SC5 & SC6 & SC7 --> VZ1
    VZ2 --> VZ1 & VZ3
```

---

## 11. The most important conventions (cheat sheet)

| Convention | Where enforced | Why it matters |
|---|---|---|
| **V1 is read-only.** No code in MAB_V2 touches `../MAB_prod/`. | Imports only. | Whatever rule "beats V1" must beat it apples-to-apples. |
| **Predict before you run** (`mab-deep-think` skill). | Skill router suggests it before any rule/threshold change. | Stops sloppy "let me just try this" runs. |
| **Baseline first.** Every experiment reports against a same-archetype V1 baseline. | `scripts/run_variants.py` looks up baseline by variant name. | Without it, "rule X gives 47% CR" is meaningless. |
| **Day-91 ΔOpt is *on baseline's grid*.** | `scripts/net_outcome.py::project_strategy` | Rules cannot exceed V1-baseline by construction; this is a feature. |
| **`coalesce_cum_rates` before `evaluate_v1_decision`.** | Every rule's `apply`, plus net_outcome loader. | Otherwise rule reads 0 from lowercase columns → ships `(control, control)` everywhere. |
| **Eval horizon = 90.** Runner doesn't stop on natural V1 convergence; runs the full 90. | `--eval-horizon 90` on both `run_baseline.py` and `run_variants.py`. | Day-91 metric needs stable reference. |
| **Variants are gated by sanity tests.** | Manual: run `pytest archetype_lab/tests/test_sanity.py` before `make_variants`. | Avoids stacking variant-on-variant fidelity errors. |
| **`historical_weight` per (cell, action).** | `Archetype.signal_action_truth[*].historical_weight` | Lets every downstream chart show which decisions rest on real data vs fallback. |

---

## 12. Glossary

- **Signal** — one of three per-request features V1 buckets on (S1, S2, S3), each `{L, M, H}` → 27 cells.
- **Action** — V1's per-request choice. Two binary positions A1, A2 → 4 treatment arms + 1 explicit `(control, control)` = **5 arms**.
- **Cell** — `(S1, S2, S3)` tuple. 27 total.
- **Signal-action pair** — `(Cell, Action)`. 27 × 5 = **135 pairs** in the grid.
- **Archetype** — per-merchant fitted bundle (volume, funnel, cell PMF, signal-action truth, merchant-wide truth). The thing the simulator draws from.
- **Variant** — synthetic alternate-behavior archetype built on top of a base merchant. Used to build a controlled difficulty ladder.
- **historical_weight** — `n_requests / (n_requests + prior_strength)`. With default `prior_strength=0`: 1.0 if observed, 0.0 if merchant-wide fallback.
- **ΔOpt / ΔCR_pp** — Day-91 traffic-weighted CR (or Prepaid for Portronics) of the strategy's picks evaluated on V1 baseline's grid, *minus* baseline's own. Always ≤ 0 for rules.
- **gap_vs_baseline_pp** — `−ΔOpt`. Always ≥ 0. Used for ranking (lower is better).
- **termination_day** — first day V1 reports `status="completed"` for the run. Speed axis.
- **Overlap with V1** — fraction of converged cells where rule's winner = V1 baseline's winner. Low overlap + small `gap_vs_baseline_pp` = the rule is making different bets that don't cost much.

---

## 13. Where to read next

If you want to … | Open
---|---
… see the full doc | `faster_convergence/CLAUDE.md`
… understand V1's threshold rule line-by-line | `../MAB_prod/mab_production_code_redesigned.py:1794–1873`
… see how a rule force-terminates a cell | `simulator/rules/base.py::force_terminate_cell` (lines 147–235)
… understand the Day-91 projection math | `scripts/net_outcome.py::project_strategy` (lines 110–178)
… reproduce an experiment end-to-end | `CLAUDE.md §Recipes: Onboard a new merchant`
… debug "everything shipped control" | `CLAUDE.md §V1 grid column names`
