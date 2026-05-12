"""Path conventions for the new compartmentalized layout.

Single source of truth for where artifacts live. All compartments use these
functions rather than building paths inline so the layout can evolve in one
place. See design spec §3 (storage layout).

Conventions:
  archetypes/<merchant_lower>/<name>.json
  archetypes/<merchant_lower>/<name>.archetype_card.html  (sibling of JSON)
  archetypes/<merchant_lower>/variants/<name>.json
  runs/<merchant_lower>/<archetype>/<kind>/<ts>/
  runs/index.csv

`archetype` here is the same string passed on `--archetype <name>`: either a
plain name (e.g. "base") or "variants/<name>". `kind` is either "baseline"
(V1-only run) or a rule name (e.g. "long_tail_projection").
"""
from __future__ import annotations

from pathlib import Path


def _validate_name(name: str, *, field: str) -> str:
    if not name:
        raise ValueError(f"{field} must be a non-empty string")
    if ".." in name or name.startswith("/"):
        raise ValueError(f"{field}={name!r} would escape the merchant directory")
    return name


def archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetypes/<merchant_lower>/<name>.json`."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetypes" / merchant.lower() / f"{name}.json"


def variant_archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetypes/<merchant_lower>/variants/<name>.json`."""
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetypes" / merchant.lower() / "variants" / f"{name}.json"


def archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve the diagnostic-card path sibling to the archetype JSON."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetypes" / merchant.lower() / f"{name}.archetype_card.html"


def variant_archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetypes" / merchant.lower() / "variants" / f"{name}.archetype_card.html"


def run_dir(
    repo_root: Path,
    merchant: str,
    *,
    archetype: str,
    kind: str,
    ts: str,
) -> Path:
    """Resolve `runs/<merchant_lower>/<archetype>/<kind>/<ts>/`.

    `archetype` may be either a plain name ("base") or a variant path
    ("variants/anti_baseline"). The "variants/" prefix is honored, producing
    `runs/<merchant>/variants/<name>/<kind>/<ts>/`.

    `kind` is "baseline" or a rule name like "long_tail_projection".
    """
    if not archetype:
        raise ValueError("archetype must be a non-empty string")
    if archetype.startswith("/"):
        raise ValueError(f"archetype={archetype!r} would escape the merchant directory")
    if archetype != "variants" and not archetype.startswith("variants/"):
        if ".." in archetype.split("/"):
            raise ValueError(f"archetype={archetype!r} contains '..'")
    _validate_name(kind, field="run kind")
    _validate_name(ts, field="timestamp")
    return Path(repo_root) / "runs" / merchant.lower() / archetype / kind / ts


def runs_index_path(repo_root: Path) -> Path:
    """Resolve the flat catalog `runs/index.csv`."""
    return Path(repo_root) / "runs" / "index.csv"
