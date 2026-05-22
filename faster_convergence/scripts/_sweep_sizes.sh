#!/usr/bin/env bash
# One-shot sweep: small + large sizes × (baseline + 5 variants × 3 rules) = 32 runs.
# Medium is intentionally skipped — at factor=1.0 it produces identical numbers
# to the existing runs/tmc/{base,variants}/... and would just waste wall time.
set -euo pipefail

MERCHANT="${MERCHANT:-TMC}"
VARIANTS=(baseline_projected variant_1_diff2 variant_2_diff4 variant_3_diff6 variant_4_diff8 variant_5_diff10)
RULES=(hard_stop traffic_convergence long_tail_projection)
SIZES=(small large)

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

started=$(date -u +%FT%TZ)
echo "[sweep] start: $started"
echo "[sweep] merchant=$MERCHANT sizes=${SIZES[*]} variants=${#VARIANTS[@]} rules=${#RULES[@]}"
echo "[sweep] expected runs: $(( ${#SIZES[@]} * (1 + ${#VARIANTS[@]} * ${#RULES[@]}) ))"
echo

run_no=0
for size in "${SIZES[@]}"; do
  echo "================ size=$size ================"

  run_no=$((run_no + 1))
  echo "[$run_no] baseline @ $size"
  python scripts/run_baseline.py --merchant "$MERCHANT" --size "$size" --no-compare > /tmp/_sweep_baseline_${size}.log 2>&1 \
    || { echo "FAILED: baseline @ $size — see /tmp/_sweep_baseline_${size}.log"; exit 1; }

  for variant in "${VARIANTS[@]}"; do
    for rule in "${RULES[@]}"; do
      run_no=$((run_no + 1))
      echo "[$run_no] variant=$variant rule=$rule @ $size"
      python scripts/run_variants.py --merchant "$MERCHANT" --variant "$variant" --rule "$rule" --size "$size" \
        > /tmp/_sweep_${size}_${variant}_${rule}.log 2>&1 \
        || { echo "FAILED: $variant/$rule @ $size — see /tmp/_sweep_${size}_${variant}_${rule}.log"; exit 1; }
    done
  done
done

ended=$(date -u +%FT%TZ)
echo
echo "[sweep] done: $ended (started $started)"
