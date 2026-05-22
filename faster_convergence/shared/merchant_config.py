"""Per-merchant data + V1 prod settings, loaded from data/<MERCHANT>/config.json.

Single point of truth so scripts and tests read the same paths and the same V1
thresholds. To onboard a new merchant: drop their CSVs and config.json into
`data/<merchant_name>/`, no Python changes required.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict


@dataclass(frozen=True)
class V1Config:
    """The merchant's prod V1 settings. Must match prod for apples-to-apples."""
    optimizing_metric: str
    sufficing_metric: str
    optimizing_threshold: float
    sufficing_threshold: float
    min_orders_for_convergence: int
    control_population_percentage: float


@dataclass(frozen=True)
class MerchantConfig:
    """Resolved paths + metadata + V1 config for one merchant."""
    merchant_dir: Path
    merchant_id: int
    merchant_name: str
    flag_meanings: Dict[str, str]
    experiment_start_date: date
    experiment_end_date: date
    v1: V1Config

    @property
    def signals_csv(self) -> Path:
        return self.merchant_dir / "signals.csv"

    @property
    def experiment_csv(self) -> Path:
        return self.merchant_dir / "experiment.csv"

    @property
    def spg_csv(self) -> Path:
        return self.merchant_dir / "spg.csv"

    @property
    def variants_spec_path(self) -> Path:
        return self.merchant_dir / "variants_spec.json"

    @property
    def archetype_path(self) -> Path:
        """Resolves to the merchant's default 'base' archetype.

        Callers wanting non-default archetypes (e.g. 'base_no_shrinkage') should
        call shared.paths.archetype_path(repo, merchant, name) directly.
        """
        return self.merchant_dir.parent.parent / "archetype_lab" / "archetypes" / self.merchant_dir.name.lower() / "base.json"

    @property
    def variants_dir(self) -> Path:
        """Resolves to archetype_lab/archetypes/<merchant>/variants/ (data nested under the archetype_lab package)."""
        return self.merchant_dir.parent.parent / "archetype_lab" / "archetypes" / self.merchant_dir.name.lower() / "variants"

    @property
    def runs_dir(self) -> Path:
        """Resolves to runs/<merchant>/base/baseline/.

        The historical pattern `cfg.runs_dir / <ts>` continues to work and now
        writes to the new layout's baseline subtree.
        """
        return self.merchant_dir.parent.parent / "runs" / self.merchant_dir.name.lower() / "base" / "baseline"

    @property
    def variant_runs_dir(self) -> Path:
        """Resolves to runs/<merchant>/variants/.

        Callers append `<variant_name>/<kind>/<ts>` to produce the full run dir.
        """
        return self.merchant_dir.parent.parent / "runs" / self.merchant_dir.name.lower() / "variants"

    def _size_root(self, size: str) -> Path:
        """Per-size subroot under runs/<merchant>/.

        Only `native` (each merchant's own fitted μ — the default size) returns
        the legacy top-level dir; all other sizes (including `medium`, which
        targets a uniform 6,500 req/day) nest under runs/<merchant>/sizes/<size>/.
        Earlier code conflated `native` and `medium` to the same path, which
        risked silently overwriting native data on a `--size medium` run.
        """
        merchant_runs = self.merchant_dir.parent.parent / "runs" / self.merchant_dir.name.lower()
        if size == "native":
            return merchant_runs
        return merchant_runs / "sizes" / size

    def runs_dir_for(self, size: str) -> Path:
        """Size-aware analogue of runs_dir. `native` writes to the legacy path."""
        return self._size_root(size) / "base" / "baseline"

    def variant_runs_dir_for(self, size: str) -> Path:
        """Size-aware analogue of variant_runs_dir. `native` writes to the legacy path."""
        return self._size_root(size) / "variants"


def _resolve_merchant_dir(merchant: str, repo_root: Path) -> Path:
    """Resolve data/<merchant>/ case-insensitively."""
    data_root = repo_root / "data"
    if not data_root.exists():
        raise FileNotFoundError(f"{data_root} does not exist; create it before adding merchants")
    exact = data_root / merchant
    if exact.is_dir():
        return exact
    for child in data_root.iterdir():
        if child.is_dir() and child.name.lower() == merchant.lower():
            return child
    raise FileNotFoundError(
        f"No data/<merchant>/ found matching '{merchant}'. "
        f"Existing: {sorted(c.name for c in data_root.iterdir() if c.is_dir())}"
    )


def load_merchant_config(merchant: str, repo_root: Path) -> MerchantConfig:
    """Read data/<merchant>/config.json and resolve paths.

    The merchant arg is matched case-insensitively against folder names under
    `data/`. The actual merchant_dir.name preserves the on-disk casing so
    downstream filenames (archetype_lab/archetypes/<lower>/, runs/<lower>/) stay stable.
    """
    merchant_dir = _resolve_merchant_dir(merchant, repo_root)
    config_path = merchant_dir / "config.json"
    if not config_path.exists():
        raise FileNotFoundError(f"missing {config_path}")

    with config_path.open() as f:
        raw = json.load(f)

    required_top = {"merchant_id", "merchant_name", "flag_meanings",
                    "experiment_start_date", "experiment_end_date", "v1_config"}
    missing = required_top - set(raw)
    if missing:
        raise ValueError(f"{config_path}: missing keys {sorted(missing)}")

    raw_v1 = raw["v1_config"]
    required_v1 = {"optimizing_metric", "sufficing_metric",
                   "optimizing_threshold", "sufficing_threshold",
                   "min_orders_for_convergence", "control_population_percentage"}
    missing_v1 = required_v1 - set(raw_v1)
    if missing_v1:
        raise ValueError(f"{config_path}: v1_config missing keys {sorted(missing_v1)}")

    v1 = V1Config(
        optimizing_metric=str(raw_v1["optimizing_metric"]),
        sufficing_metric=str(raw_v1["sufficing_metric"]),
        optimizing_threshold=float(raw_v1["optimizing_threshold"]),
        sufficing_threshold=float(raw_v1["sufficing_threshold"]),
        min_orders_for_convergence=int(raw_v1["min_orders_for_convergence"]),
        control_population_percentage=float(raw_v1["control_population_percentage"]),
    )
    return MerchantConfig(
        merchant_dir=merchant_dir,
        merchant_id=int(raw["merchant_id"]),
        merchant_name=str(raw["merchant_name"]),
        flag_meanings=dict(raw["flag_meanings"]),
        experiment_start_date=datetime.strptime(raw["experiment_start_date"], "%Y-%m-%d").date(),
        experiment_end_date=datetime.strptime(raw["experiment_end_date"], "%Y-%m-%d").date(),
        v1=v1,
    )
