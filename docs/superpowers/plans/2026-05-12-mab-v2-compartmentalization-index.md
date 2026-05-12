# MAB_V2 Compartmentalization — Implementation Index

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement each phase plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compartmentalize the MAB_V2 repo into `shared/`, `archetype_lab/`, `evaluation/`, and `viz/` per the design spec at `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md`.

**Strategy:** Four phased PRs. Tests stay green at every phase boundary. Stoppable after any phase with the repo in a coherent state.

## Phase plans

| Phase | File | Goal | Verification gate |
|---|---|---|---|
| 1 | `2026-05-12-mab-v2-phase1-shared.md` | Stand up `shared/`; relocate schemas + merchant_config; introduce schema versioning. `simulator/__init__.py` becomes a re-export shim. | All 46 existing tests + new shared/ schema tests pass. |
| 2 | `2026-05-12-mab-v2-phase2-archetype-lab.md` | Stand up `archetype_lab/`; move fitting + generator + variants + their CLIs + tests. CLI invocations change. `archetypes/<merchant>/<name>.json` layout. | All tests pass; `python -m archetype_lab.cli.fit --merchant TMC --name base` produces an archetype identical (modulo timestamp) to the old script. |
| 3 | `2026-05-12-mab-v2-phase3-evaluation.md` | Stand up `evaluation/`; move runner + rules + their CLIs + tests. `simulator/` deleted. `evaluation/scoring.py` is a temporary re-export of comparison logic. | All tests pass; new run commands produce run dirs at the new path; auto-compare still writes `comparison_to_prod.md` (via temporary re-export). |
| 4 | `2026-05-12-mab-v2-phase4-viz.md` | Stand up `viz/`; split comparison scripts into scoring math + viz cards; build `archetype_card.html` from scratch; activate `runs/index.csv`; delete `scripts/`. | All tests pass; each card renders as valid HTML; index populated for all new runs. |

## Cross-cutting rules (apply to every phase)

- **V2 rule development is paused.** No new rules land during this refactor.
- **V1 (`../MAB_prod/`) stays read-only.** Untouched.
- **CLAUDE.md is updated incrementally** at each phase boundary, not batched at the end.
- **Frequent commits.** TDD: write test → run (fail) → write code → run (pass) → commit. Each task ends in a commit.
- **No `--no-verify` flags.** Pre-commit hooks must pass.

## Open the design spec

Before starting any phase, read the design spec for full context:

`docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md`

## After all four phases

- Run the smoke test end-to-end: `pytest -m smoke`.
- Confirm `runs/index.csv` is populated.
- Open one of each card (`archetype_card.html`, `simulation_card.html`, `rule_eval_card.html`) and manually validate the step.
- Confirm CLAUDE.md reflects the new layout and recipes.
