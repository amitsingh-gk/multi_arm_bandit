"""CLI for the measurement_card (convergence_similarity + net_outcome combined)."""
from __future__ import annotations

import argparse
from pathlib import Path

from viz.measurement_card import render_measurement_card


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    ap.add_argument("--out-dir", type=Path, default=None,
                    help="Override output directory (default: runs/<m>/variants/_summary/<next_run>/).")
    args = ap.parse_args()
    out = render_measurement_card(args.merchant, out_dir=args.out_dir)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
