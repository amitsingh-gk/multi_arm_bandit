"""CLI: render the cross-merchant dashboard.

    python -m viz.cli.cross_merchant_dashboard
"""
from __future__ import annotations

from viz.cross_merchant_dashboard import render_cross_dashboard


def main() -> None:
    stable, archive = render_cross_dashboard()
    print(f"stable:  {stable}")
    print(f"archive: {archive}")


if __name__ == "__main__":
    main()
