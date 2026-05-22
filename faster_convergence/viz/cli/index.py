"""CLI: render the visualization index for one merchant.

  python -m viz.cli.index --merchant TMC
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from viz.index_card import render_index  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    ap.add_argument("--out", default=None,
                    help="Override output path; defaults to runs/<m_lower>/index.html")
    args = ap.parse_args()
    out = Path(args.out) if args.out else None
    p = render_index(args.merchant, out_path=out)
    print(p)


if __name__ == "__main__":
    main()
