# Plan — Merchant size tiers (small / medium / large)

**Date:** 2026-05-18
**Branch:** `refactor/compartmentalization`
**Pinned predecessor:** commit `c4cad13` (snapshot of Phase-2 viz slice).

## Context

The current sim/viz stack runs one merchant (TMC) at its empirical volume (~6.5k req/day) and answers "does rule X help on this merchant's variants?" The next experimental question is **conditional on merchant size**: "does hard_stop_7d cost too much CR on small merchants but fine on large ones?" The decision this feeds is a size-conditioned rule recommendation, e.g. `ship long_tail_projection for small, hard_stop for large`.

V1's convergence is order-volume-bounded (`min_orders_for_convergence=200`); at lower request volume the rules' value should grow — fewer cells reach the threshold within a fixed horizon, so projection / early-stop rules matter more. The size sweep is the cleanest experimental probe of that hypothesis.

**Constraint from user:** purely additive over the existing scaffolding. No tear-down. Dashboard layout stays; only the bottom two sections gain a size toggle.

## Design decisions

1. **One archetype per merchant; size is a runtime parameter.** Not a separate fitted artifact. Avoids JSON proliferation and keeps `fidelity_summary` legible.
2. **σ scales proportionally with μ** (CV-preserving). Decouples size effect from noise effect.
3. **Sizes are absolute target volumes**, not multipliers — for cross-merchant comparability. Each merchant's scale-factor is derived: `factor = TARGET_VOLUME[size] / archetype.daily_total_requests.mean`. Registry:
   ```python
   SIZES = {"small": 1000, "medium": 6500, "large": 10000}  # target req/day
   ```
   For TMC (μ ≈ 6500): factors 0.154× / 1.0× / 1.54×. **Caveat:** "large" being only 1.5× medium may not adequately probe the large-merchant regime. After the first sweep, if differences look flat, bump large to 30000 (~5×) and re-run. Cheap.
4. **Horizon = 30 days for all sizes.** Report `% converged by 30d` and `parity_at_30d` (winner correctness conditional on convergence). Small merchants will be heavily right-censored — that *is* the finding.

## Files touched (additive)

- `shared/sizes.py` — **new.** `SIZES` registry + `scale_archetype(archetype, target_volume) -> Archetype` + `scale_factor_for(archetype, size_label) -> float`. Returns a deepcopy with scaled `daily_total_requests` and stamped `provenance.size = {label, target_volume, factor}`.
- `shared/tests/test_sizes.py` — **new.** Asserts CV preservation, joint_cell_pmf unchanged, signal_action_truth identity, factor math.
- `shared/paths.py` — **edit.** Add optional `size` kwarg to run-dir helpers; when present, path becomes `runs/<m>/<size>/...`. When omitted, falls back to existing layout for backwards-compat with `medium` symlinked/moved.
- `scripts/run_baseline.py`, `scripts/run_variants.py` — **edit.** Add `--size {small,medium,large}` flag (default `medium`). Before `run_simulation`, scale the archetype via `scale_archetype`. Write outputs under the size-segmented run dir.
- `scripts/convergence_similarity.py`, `scripts/net_outcome.py` — **edit.** Discover runs under the new layout (`runs/<m>/<size>/variants/...`); when `--size` provided, restrict; otherwise iterate over all sizes and emit a `size` column.
- `viz/dashboard.py` — **edit.** Additive only:
  - New helper `_size_toggle_buttons(...)` returning Plotly `updatemenus` config.
  - New helper `_rule_size_leaderboard(net_df) -> go.Figure` rendering the 3×3 rule×size table at the top of section 3.
  - Modify `_performance_heatmap` and `_realized_dcr_heatmap` to accept a list of `net_df` keyed by size and emit one trace per size, hidden behind size buttons (default: medium visible).
  - The convergence-similarity table (HTML, not Plotly): render 3 tables stacked in separate `<div>`s with size-class names; inject a 10-line inline JS toggle for the button group.
- `viz/cli/dashboard.py` — **edit.** No interface change; just plumb the per-size discovery through.

## Migration step (one-time)

```bash
# move existing TMC runs to runs/tmc/medium/
mkdir -p runs/tmc/medium
git mv runs/tmc/base runs/tmc/medium/base
git mv runs/tmc/variants runs/tmc/medium/variants
```

Keep dashboards/, _summary/ at the top level (they are merchant-level, not size-level).

## Implementation order

1. `shared/sizes.py` + tests. (Cheap, no I/O.)
2. Path helpers: extend `shared/paths.py` with optional `size` kwarg.
3. CLI flag in `run_baseline.py` + `run_variants.py`. Smoke: `python scripts/run_baseline.py --merchant TMC --size small --max-days 5`.
4. Run the full sweep on TMC: 3 sizes × (1 baseline + 5 variants × 3 rules) = 48 sims. Overnight.
5. Re-run `convergence_similarity.py` + `net_outcome.py` per size.
6. Dashboard: add Level-1 leaderboard + size buttons. Re-render `runs/tmc/dashboard.html`.
7. Look at the result. If "large" looks too close to "medium", bump to 30k and re-run.

## Verification

- `pytest -q` — no regressions on existing 102 tests.
- `pytest shared/tests/test_sizes.py` — new tests pass.
- `python scripts/run_baseline.py --merchant TMC --size small --max-days 5 --seed 42` — emits a run dir under `runs/tmc/small/base/baseline/`; `daily_summary.csv` `total` column averages ≈ 1000.
- `python -m viz.cli.dashboard --merchant TMC` — opens `runs/tmc/dashboard.html`; the top of section 3 shows the 3×3 leaderboard; the heatmap and parity table have a `[small | medium | large]` button group; default-visible = medium identical to current.
- Sanity: at `--size small --max-days 30`, fewer cells should hit V1 convergence than at medium with the same horizon — confirming the hypothesis-probe regime is real.

## Out of scope (deferred)

- Cross-merchant rollup (blocked on a second merchant).
- Power curves over a denser size grid (only 3 tiers for now).
- Per-merchant size overrides in `data/<m>/config.json` (centralized registry is enough until needs diverge).
