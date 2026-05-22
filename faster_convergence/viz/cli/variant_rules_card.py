"""CLI: render the per-(merchant, variant) cross-rule HTML card.

    python -m viz.cli.variant_rules_card --merchant TMC --variant baseline_projected
    python -m viz.cli.variant_rules_card --merchant TMC --variant baseline_projected --out-dir /abs/path
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from viz.variant_rules_card import render_variant_rules_card  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True, help="e.g. TMC")
    ap.add_argument("--variant", required=True, help="e.g. baseline_projected")
    ap.add_argument(
        "--out-dir", default=None,
        help="Absolute path; defaults to runs/<m_lower>/variants/<variant>/",
    )
    args = ap.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else None
    path = render_variant_rules_card(args.merchant, args.variant, out_dir=out_dir)
    print(str(path.resolve()))


if __name__ == "__main__":
    main()
