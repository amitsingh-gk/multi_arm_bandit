"""CLI: render the per-rule × all-variants HTML card for one merchant.

    python -m viz.cli.variant_comparison_card --merchant TMC --rule hard_stop
    python -m viz.cli.variant_comparison_card --merchant TMC --rule hard_stop --out-dir /abs/path
"""
from __future__ import annotations

import argparse
from pathlib import Path

from viz.variant_comparison_card import render_variant_comparison_card


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    ap.add_argument("--rule", required=True,
                    help="One of: hard_stop, traffic_convergence, long_tail_projection")
    ap.add_argument("--out-dir", default=None,
                    help="Absolute path; defaults to runs/<m_lower>/variants/_summary/<ts>/")
    args = ap.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else None
    path = render_variant_comparison_card(args.merchant, args.rule, out_dir=out_dir)
    print(str(path.resolve()))


if __name__ == "__main__":
    main()
