# MAB_V2 — Convergence Acceleration Workspace

## Goal

Long-tail signal groups in the current MAB optimizer take **~100+ days** to converge. This workspace is the 2-week effort to bring that timeline down significantly through (a) a simulator that lets us run experiments offline against real-merchant-fitted data, and (b) targeted convergence rules and Bayesian methods evaluated against the V1 baseline.

## 2-week roadmap

### Week 1 — Simulator + Quick Experiments

**Phase 1 — Build simulator** *(ETA: Friday 01 May)*
- Synthetic data generator that mimics real merchant behavior
- Wires into existing V1 `update_arm()` (no V1 modifications)
- Sanity-check against ≥1 historical experiment

**Phase 2 — Baseline + 4 quick rules** *(ETA: Friday 08 May)*
- Baseline run on current production logic — reference for all comparisons
- Implement and simulate against baseline:
  1. Reduce signals/actions or both
  2. Hard stop at 30 days
  3. Stop at 80% traffic convergence
  4. Long-tail projection / signal clubbing

### Week 2 — Sophisticated Experiments + Tech Plan

**Phase 3** *(ETA: Friday 15 May)*
- Bayesian Beta-Binomial decision rule + simulate
- Thompson sampling allocation (with 5% floor) + simulate
- Combined-config run + "what works / what doesn't" writeup + production tech plan

## Code map

| Path | Role |
|---|---|
| `../MAB_prod/mab_production_code_redesigned.py` | **V1 baseline.** Read-only. The `MABOptimizer` class with the 3 public methods. |
| `../MAB_prod/test_mab_optimizer.py` | V1 tests. Reference for behavior contracts. |
| `../MAB_prod/generate_report.py` | V1 reporting. Can be reused for V2 outputs. |
| `MAB_V2/simulator/` *(to be created in Phase 1)* | Synthetic data generator. Calls V1 `update_arm()`. |
| `MAB_V2/experiments/` *(to be created in Phase 2)* | Experiment configs and run scripts for each rule. |
| `MAB_V2/v2_rules/` *(to be created in Phase 2/3)* | New convergence rules and Bayesian methods. Wraps V1 — never modifies it. |
| `MAB_V2/docs/` | Design notes, including `simulator_design.md`. |

V2 code imports V1 directly (e.g., `sys.path.append('../MAB_prod')`). V1 stays untouched as the apples-to-apples baseline.

## Skills available in this project

- **`mab-current-version`** — Grounding in V1's `MABOptimizer`: state shape, the 3 public methods, current convergence logic, why long tails take 100+ days. Invoke when you need V1 context before reasoning about a change.
- **`mab-deep-think`** — Reasoning discipline for convergence questions. 5-step checklist: state mechanism → name assumption → predict outcome → list falsifiers → run + compare. Invoke before any non-trivial design decision.
- **`running-mab-experiments`** — Operational skill for running experiments against the simulator. Stub until Phase 1 finishes; will document config schema, baseline-vs-treatment conventions, parallel dispatch.

## Agents available

### Project-scoped (in `MAB_V2/.claude/agents/`)

- **`simulator-design-reviewer`** — Audits the simulator for fidelity bias. Dispatch when the simulator (or any change to it) is ready for review, before using it for decisions.

### User-global (in `~/.claude/agents/`)

- **`lead-ds-critic`** — Senior data scientist critique: statistical rigor, sample size, identifiability, confounders, whether the metric measures what we claim. Dispatch after a major design or experimental result.
- **`logic-reviewer`** — Verifies clear application of logic: invariants, edge cases, code matches spec. Dispatch after implementing a rule or decision function.
- **`explainability-reviewer`** — Audits readability and simplicity. Dispatch before merging any non-trivial module.

## Conventions

- **V1 is read-only.** Never modify `../MAB_prod/`. All V2 changes are additive in this workspace, wrapping V1.
- **Baseline first.** Every experiment must report against the V1 baseline run. No standalone "looks good" claims.
- **Predict before you run.** The `mab-deep-think` skill formalizes this — write down the expected simulator outcome before executing, then explain the gap.
- **Reviewers, not rubber stamps.** When dispatching review agents, give them enough context (paths, what changed, what the claim is) that they can disagree with you usefully.
- **No silent fallbacks.** The simulator records when a cell uses fallback data (sparse) vs historical mean (dense). Audit trails matter when results look surprising.

## What's NOT here yet

- The simulator itself (Phase 1 deliverable).
- The 5 merchants' historical data and their selection rationale.
- The Phase 1 sanity-check criterion (TBD against the first historical experiment we replay).
- The `mab-experimenter` agent for parallel runs (deferred until Phase 2 needs it).
