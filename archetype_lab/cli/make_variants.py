"""Generate N variant archetypes for a merchant from a declarative spec.

Usage:
    python -m archetype_lab.cli.make_variants --merchant TMC
    python -m archetype_lab.cli.make_variants --merchant TMC --spec custom_spec.json --force

Reads `data/<merchant>/variants_spec.json` (or --spec override). Each variant
inherits the base merchant's volume/funnel/cell distribution and rebuilds only
signal_action_truth by *swapping* CR + prepaid between the base's top-CR arm
and the spec winner in cells where they differ. Writes outputs to
`archetype_lab/archetypes/<merchant_lower>/variants/<name>.json`.

Spec format (data/<merchant>/variants_spec.json):

    {
      "variants": [
        {"name": "uniform_winner_11", "winner": [1, 1]},
        {"name": "mixed_pattern", "winners": {"L,L,L": [0, 1], "*": [1, 0]}}
      ]
    }

`winner` (singular): every cell gets that winner. Shorthand for uniform.
`winners` (plural): per-cell map keyed "S1,S2,S3"; '*' is the default for unlisted cells.

Precondition: base merchant's sanity tests should be green
(`pytest tests/test_sanity.py -v`). Variants whose base hasn't been verified
inherit unverified fidelity. This script does not enforce — onus is on the user.
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Tuple

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config
from shared.archetype_schema import Archetype
from shared.paths import variant_archetype_path
from archetype_lab.variants import make_variant


Cell = Tuple[str, str, str]
Action = Tuple


def _parse_cell_key(key: str) -> Cell:
    parts = [p.strip() for p in key.split(",")]
    if len(parts) != 3:
        raise ValueError(f"cell key must be 'S1,S2,S3'; got {key!r}")
    return tuple(parts)  # type: ignore[return-value]


def _parse_action(value) -> Action:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"action must be a 2-element list [A1, A2]; got {value!r}")
    return tuple(value)  # type: ignore[return-value]


def _build_winner_per_cell(spec: dict, base: Archetype) -> Dict[Cell, Action]:
    """Expand a variant spec entry into a full {cell: action} map covering base.joint_cell_pmf."""
    cells = list(base.joint_cell_pmf.keys())
    if "winner" in spec:
        winner = _parse_action(spec["winner"])
        return {cell: winner for cell in cells}
    if "winners" in spec:
        raw = spec["winners"]
        default_action = _parse_action(raw["*"]) if "*" in raw else None
        per_cell_overrides = {
            _parse_cell_key(k): _parse_action(v) for k, v in raw.items() if k != "*"
        }
        out: Dict[Cell, Action] = {}
        for cell in cells:
            if cell in per_cell_overrides:
                out[cell] = per_cell_overrides[cell]
            elif default_action is not None:
                out[cell] = default_action
            else:
                raise ValueError(
                    f"variant {spec.get('name', '?')!r}: cell {cell} has no winner "
                    f"and no '*' default in 'winners'"
                )
        return out
    raise ValueError(
        f"variant {spec.get('name', '?')!r}: must specify 'winner' or 'winners'"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True, help="Merchant folder under data/")
    parser.add_argument("--spec", type=Path, default=None,
                        help="Path to variants spec. Defaults to data/<merchant>/variants_spec.json.")
    parser.add_argument("--force", action="store_true",
                        help="Overwrite existing variant JSONs.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)

    if not cfg.archetype_path.exists():
        raise SystemExit(
            f"missing base archetype {cfg.archetype_path}. "
            f"Run: python scripts/fit_archetype.py --merchant {args.merchant}"
        )

    spec_path = args.spec if args.spec is not None else cfg.variants_spec_path
    if not spec_path.exists():
        raise SystemExit(f"missing variants spec {spec_path}")

    with spec_path.open() as f:
        spec_doc = json.load(f)
    variants = spec_doc.get("variants")
    if not isinstance(variants, list) or not variants:
        raise SystemExit(f"{spec_path}: 'variants' must be a non-empty list")

    base = Archetype.from_json(cfg.archetype_path)

    print(f"base: {cfg.archetype_path}")
    print()

    seen_names: set = set()
    for entry in variants:
        name = entry.get("name")
        if not name:
            raise SystemExit(f"variant entry missing 'name': {entry}")
        if name in seen_names:
            raise SystemExit(f"duplicate variant name {name!r} in {spec_path}")
        seen_names.add(name)

        winner_per_cell = _build_winner_per_cell(entry, base)

        out_path = variant_archetype_path(REPO, args.merchant, name)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists() and not args.force:
            print(f"  SKIP {name}: {out_path} exists (use --force to overwrite)")
            continue

        v = make_variant(base, winner_per_cell)
        v.to_json(out_path)

        n_flipped = int(v.provenance.get("variant_n_flipped_cells", 0))
        unique_winners = set(winner_per_cell.values())
        winner_desc = (
            f"uniform={next(iter(unique_winners))}"
            if len(unique_winners) == 1
            else f"{len(unique_winners)} distinct winners across {len(winner_per_cell)} cells"
        )
        print(f"  WROTE {out_path.name}  (flipped={n_flipped}, {winner_desc})")

    print()
    print(f"done. {len(seen_names)} variant(s) processed.")


if __name__ == "__main__":
    main()
