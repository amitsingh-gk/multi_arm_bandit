"""Path conventions for the new compartmentalized layout.

Single source of truth for where artifacts live. All compartments use these
functions rather than building paths inline so the layout can evolve in one
place. See design spec §3 (storage layout).

Conventions:
  archetype_lab/archetypes/<merchant_lower>/<name>.json
  archetype_lab/archetypes/<merchant_lower>/<name>.archetype_card.html  (sibling of JSON)
  archetype_lab/archetypes/<merchant_lower>/variants/<name>.json
  runs/<merchant_lower>/<archetype>/<kind>/<ts>/
  runs/index.csv

`archetype` here is the same string passed on `--archetype <name>`: either a
plain name (e.g. "base") or "variants/<name>". `kind` is either "baseline"
(V1-only run) or a rule name (e.g. "long_tail_projection").
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional


# Pattern: `<YYYY-MM-DD>_run_<NN>` — 2-digit zero-padded N keeps lex sort honest
# up to 99 runs per day. If we ever cross 99 we can grow to 3 digits.
RUN_NAME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}_run_\d{2}$")


def _validate_name(name: str, *, field: str) -> str:
    if not name:
        raise ValueError(f"{field} must be a non-empty string")
    if ".." in name or name.startswith("/"):
        raise ValueError(f"{field}={name!r} would escape the merchant directory")
    return name


def archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetype_lab/archetypes/<merchant_lower>/<name>.json`."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetype_lab" / "archetypes" / merchant.lower() / f"{name}.json"


def variant_archetype_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve `archetype_lab/archetypes/<merchant_lower>/variants/<name>.json`."""
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetype_lab" / "archetypes" / merchant.lower() / "variants" / f"{name}.json"


def archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve the diagnostic-card path sibling to the archetype JSON."""
    _validate_name(name, field="archetype name")
    return Path(repo_root) / "archetype_lab" / "archetypes" / merchant.lower() / f"{name}.archetype_card.html"


def variant_archetype_card_path(repo_root: Path, merchant: str, name: str) -> Path:
    """Resolve the diagnostic-card path sibling to a variant archetype JSON."""
    _validate_name(name, field="variant name")
    return Path(repo_root) / "archetype_lab" / "archetypes" / merchant.lower() / "variants" / f"{name}.archetype_card.html"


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
    if ".." in archetype.split("/"):
        raise ValueError(f"archetype={archetype!r} contains '..'")
    _validate_name(kind, field="run kind")
    _validate_name(ts, field="timestamp")
    return Path(repo_root) / "runs" / merchant.lower() / archetype / kind / ts


def runs_index_path(repo_root: Path) -> Path:
    """Resolve the flat catalog `runs/index.csv`."""
    return Path(repo_root) / "runs" / "index.csv"


def next_run_name(parent: Path, today: Optional[date] = None) -> str:
    """Return `<YYYY-MM-DD>_run_<NN>` — the next available run-dir name for today under `parent`.

    Counts existing dirs in `parent` whose name starts with today's date prefix
    and matches `RUN_NAME_PATTERN`, then returns the next NN (2-digit, zero-padded).
    Safe to call even when `parent` does not exist yet.
    """
    if today is None:
        today = datetime.now(timezone.utc).date()
    date_prefix = today.isoformat()  # 2026-05-12
    if parent.is_dir():
        existing = [
            p.name for p in parent.iterdir()
            if p.is_dir() and p.name.startswith(date_prefix + "_run_")
            and RUN_NAME_PATTERN.match(p.name)
        ]
    else:
        existing = []
    next_n = len(existing) + 1
    return f"{date_prefix}_run_{next_n:02d}"


def latest_run_dir(parent: Path) -> Optional[Path]:
    """Return the most recent run dir under `parent`, or None.

    Filters children by `RUN_NAME_PATTERN` and picks the lexicographic max —
    which is also the chronological max because the name format is sortable.
    """
    if not parent.is_dir():
        return None
    candidates = sorted(
        p for p in parent.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name)
    )
    return candidates[-1] if candidates else None
