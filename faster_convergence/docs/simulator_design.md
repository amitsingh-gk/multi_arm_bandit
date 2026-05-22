# Simulator Design

Captures decisions reached during the project-kickoff brainstorm so they survive the conversation. **Status: design only — no code written yet.**

## Purpose

A synthetic data generator that:

1. Mimics real merchant behavior closely enough to be trusted for offline convergence experiments.
2. Emits a daily `metrics_df` whose schema matches what V1's `update_arm()` already consumes — so the simulator drives V1 and any V2 rules with no V1 changes.
3. Lets us replay or perturb historical experiments to test convergence-acceleration ideas (Phase 2 quick rules, Phase 3 Bayesian methods) without touching production traffic.

## Inputs

- **5 real merchants.** Specific selection TBD; aim for a mix of high-volume merchants (where most signal cells have dense history) and long-tail-heavy merchants (where the convergence pain lives). Recording which 5 and why is part of Phase 1.
- For each merchant: historical order data over a window long enough to fit signal distributions and per-cell behavior reliably (at minimum, a window covering a completed real experiment we can use for sanity check).

## Signal distribution fitting

Per merchant, fit two layers:

- **Marginals.** For each signal `Si`, fit `P(Si = value)` from the data. Captures base rates.
- **Joint.** For the full cross-product of signals `(S1, S2, ..., Sk)`, fit `P(S1, ..., Sk)`. Captures correlations between signals (e.g., first-time buyers tend to also be low-AOV) that the marginals miss.

**Noise.** Add empirical noise calibrated from the data's actual variability (daily and weekly), not arbitrary constants. Daily counts of orders falling into each cell should match the variance observed in real data — not be drawn from a clean Poisson if the real series isn't Poisson.

## Behavior model — option (A): direct historical means

For each `(signal-cell, action)` pair:

- True conversion rate (CR) = historical mean CR observed in that cell × action in real data.
- True prepaid rate = historical mean prepaid rate, similarly.

These are the simulator's "ground truth" — what an arm pull from that cell will return on expectation, with sampling noise around it.

### Sparse-cell fallback — option (iii) with N=20

Long-tail cells × every action will have many `(cell, action)` pairs with very few historical observations. To keep the long tail visible without inventing data:

- **Dense cells** (≥20 observations for the `(cell, action)` pair): use the historical mean directly.
- **Sparse cells** (<20 observations): fall back to the merchant-wide mean for that action across all cells (i.e., the action's overall historical CR for this merchant).
- Each cell records which source it used (`"historical"` or `"fallback"`), so any surprising experiment result can be audited back to its data source.

`N=20` is a starting threshold. Tune in Phase 1 once we see the actual sparsity distribution.

## Wiring with V1

The simulator emits a daily `metrics_df` matching the schema V1's `MABOptimizer.update_arm()` already accepts (see `../MAB_prod/mab_production_code_redesigned.py`). The driver loop is:

```
state = MABOptimizer.initialise_mab_state(...)
for day in range(1, max_days + 1):
    metrics_df = simulator.step(day, state)   # generates orders, applies arm pulls, returns metrics
    state, results = MABOptimizer.update_arm(experiment_state=state, metrics_df=metrics_df, ...)
    if results['status'] == 'completed':
        break
```

V2 rules (Phase 2/3) sit between `simulator.step` and `update_arm` (or wrap `update_arm` itself), evaluated against this same simulator-driven loop.

## Open items deferred to Phase 1 implementation

- **Sanity-check criterion.** "Sanity-check against ≥1 historical experiment" needs to be made concrete with real data in hand. Starting proposal: simulator's converged winning arm matches the real experiment's winner; convergence day within ±20% of actual. Refine once we replay the first experiment.
- **Truth: fixed vs Bayesian per run.** Default = fixed-per-run (truth = historical mean, frozen for the duration of one simulation). If we later want run-to-run variability, draw the truth from a Beta posterior centered on the historical mean.
- **Time-axis modeling.** Daily order-volume curve, day-of-week effects, holidays. Decide whether to fit these or assume constant daily volume initially.
- **Which 5 merchants.** Selection criteria and the chosen list.

## Non-goals

- Modeling causal action effects beyond what's directly observable from history. Action lift is *whatever the historical data shows*; we don't try to identify it cleanly.
- Modeling exogenous shocks (campaigns, promos, holidays) beyond what daily noise captures.
- Modifying V1 in any way to make integration easier. The simulator adapts to V1's interface, not the other way around.

## Review checkpoint

Before the simulator is used for any Phase-2 decision, dispatch the `simulator-design-reviewer` agent (see `MAB_V2/.claude/agents/simulator-design-reviewer.md`) to audit fidelity bias.
