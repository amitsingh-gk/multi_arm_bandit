"""CLI: render the single curated dashboard.

    python -m viz.cli.dashboard --merchant TMC
"""
from __future__ import annotations

import argparse

from viz.dashboard import render_dashboard


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", required=True)
    args = ap.parse_args()
    stable, archive = render_dashboard(args.merchant)
    print(f"stable:  {stable}")
    print(f"archive: {archive}")


if __name__ == "__main__":
    main()
