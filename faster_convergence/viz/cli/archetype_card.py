"""CLI: render the archetype fidelity HTML card for one merchant.

    python -m viz.cli.archetype_card --merchant TMC --name base
    python -m viz.cli.archetype_card --path /abs/path/to/archetype.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.paths import archetype_path as resolve_archetype_path  # noqa: E402
from viz.archetype_card import render_archetype_card  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", help="Merchant name (case-insensitive). Required unless --path is given.")
    ap.add_argument("--name", default="base", help="Archetype name (filename stem). Defaults to 'base'.")
    ap.add_argument("--path", default=None,
                    help="Absolute archetype JSON path; overrides --merchant/--name.")
    ap.add_argument("--out", default=None,
                    help="Absolute output HTML path; defaults to the canonical sibling path.")
    args = ap.parse_args()

    if args.path:
        archetype_path = Path(args.path)
    else:
        if not args.merchant:
            ap.error("--merchant is required unless --path is supplied")
        archetype_path = resolve_archetype_path(REPO, args.merchant, args.name)

    if not archetype_path.exists():
        ap.error(f"archetype JSON not found: {archetype_path}")

    out_path = Path(args.out) if args.out else None
    written = render_archetype_card(archetype_path, out_path=out_path)
    print(str(written.resolve()))


if __name__ == "__main__":
    main()
