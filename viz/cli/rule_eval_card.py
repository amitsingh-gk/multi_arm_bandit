"""CLI: render the per-(variant x rule) HTML eval card.

    python -m viz.cli.rule_eval_card --merchant TMC --variant baseline_projected --rule hard_stop
    python -m viz.cli.rule_eval_card --run-dir <absolute_path>
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from viz.rule_eval_card import render_rule_eval_card  # noqa: E402

from shared.paths import RUN_NAME_PATTERN as _TS_PATTERN  # noqa: E402


def _latest_ts(parent: Path) -> Optional[Path]:
    if not parent.exists():
        return None
    cs = sorted(p for p in parent.iterdir() if p.is_dir() and _TS_PATTERN.match(p.name))
    return cs[-1] if cs else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--merchant", default=None, help="e.g. TMC. Combine with --variant + --rule.")
    ap.add_argument("--variant", default=None)
    ap.add_argument("--rule", default=None)
    ap.add_argument("--run-dir", default=None,
                    help="Absolute path to a rule run dir. Overrides auto-discovery.")
    ap.add_argument("--baseline-run-dir", default=None,
                    help="Absolute path to the variant-baseline run dir. Default: most-recent under variant root.")
    args = ap.parse_args()

    if args.run_dir:
        rule_dir = Path(args.run_dir).resolve()
    else:
        if not (args.merchant and args.variant and args.rule):
            ap.error("provide --run-dir OR all of --merchant / --variant / --rule")
        rule_root = REPO / "runs" / args.merchant.lower() / "variants" / args.variant / args.rule
        rule_dir = _latest_ts(rule_root)
        if rule_dir is None:
            ap.error(f"no timestamp dirs under {rule_root}")

    baseline_dir = Path(args.baseline_run_dir).resolve() if args.baseline_run_dir else None
    out = render_rule_eval_card(rule_dir, baseline_dir)
    print(str(out.resolve()))


if __name__ == "__main__":
    main()
