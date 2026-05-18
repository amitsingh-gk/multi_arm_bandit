"""CLI: render the V1 baseline simulation card HTML for one run.

    python -m viz.cli.simulation_card --merchant TMC
    python -m viz.cli.simulation_card --run-dir <absolute_path>

Default: pick the latest run under `runs/<merchant_lower>/base/baseline/`
matching `RUN_NAME_PATTERN` via `shared.paths.latest_run_dir`.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.paths import latest_run_dir  # noqa: E402
from viz.simulation_card import render_simulation_card  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", default=None, help="e.g. TMC (case-insensitive).")
    ap.add_argument("--run-dir", default=None,
                    help="Absolute path to a baseline run dir. Overrides auto-discovery.")
    args = ap.parse_args()

    if args.run_dir:
        run_dir = Path(args.run_dir).resolve()
    else:
        if not args.merchant:
            ap.error("provide --run-dir OR --merchant")
        parent = REPO / "runs" / args.merchant.lower() / "base" / "baseline"
        run_dir = latest_run_dir(parent)
        if run_dir is None:
            ap.error(f"no baseline runs under {parent}")

    out = render_simulation_card(run_dir)
    print(str(out.resolve()))


if __name__ == "__main__":
    main()
