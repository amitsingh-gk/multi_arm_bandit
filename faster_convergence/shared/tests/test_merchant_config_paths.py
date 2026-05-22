"""Tests that MerchantConfig path properties return the NEW layout
post-Phase-2 migration:

  archetype_path     -> archetype_lab/archetypes/<merchant>/base.json
  variants_dir       -> archetype_lab/archetypes/<merchant>/variants/
  runs_dir           -> runs/<merchant>/base/baseline/
  variant_runs_dir   -> runs/<merchant>/variants/

These properties hard-code 'base' as the archetype name. Callers that want
non-default archetypes should use shared.paths functions directly.
"""
from datetime import date
from pathlib import Path

from shared.merchant_config import MerchantConfig, V1Config


def _cfg(repo_root: Path) -> MerchantConfig:
    return MerchantConfig(
        merchant_dir=repo_root / "data" / "TMC",
        merchant_id=22,
        merchant_name="The Man Company",
        flag_meanings={},
        experiment_start_date=date(2025, 1, 1),
        experiment_end_date=date(2025, 1, 14),
        v1=V1Config("conversion_rate", "prepaid", 0.01, 0.015, 200, 0.2),
    )


def test_archetype_path_uses_base_under_per_merchant_subdir(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.archetype_path == tmp_path / "archetype_lab" / "archetypes" / "tmc" / "base.json"


def test_variants_dir_under_per_merchant_subdir(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.variants_dir == tmp_path / "archetype_lab" / "archetypes" / "tmc" / "variants"


def test_runs_dir_uses_base_baseline(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.runs_dir == tmp_path / "runs" / "tmc" / "base" / "baseline"


def test_variant_runs_dir_under_per_merchant_subdir(tmp_path: Path):
    cfg = _cfg(tmp_path)
    assert cfg.variant_runs_dir == tmp_path / "runs" / "tmc" / "variants"
