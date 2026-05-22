"""CLI: render the per-merchant cross-rule leaderboard HTML card."""
from __future__ import annotations

import argparse
from pathlib import Path

from viz.merchant_leaderboard_card import render_merchant_leaderboard_card


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True, help="Merchant name, e.g. TMC")
    ap.add_argument("--out-dir", default=None,
                    help="Absolute output dir. Defaults to "
                         "runs/<m_lower>/variants/_summary/<utc_ts>/.")
    args = ap.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else None
    path = render_merchant_leaderboard_card(args.merchant, out_dir)
    print(str(path.resolve()))


if __name__ == "__main__":
    main()
