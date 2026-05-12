import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT.parent / "MAB_prod"))

from shared.merchant_config import load_merchant_config


@pytest.fixture(scope="session")
def tmc_config():
    return load_merchant_config("TMC", REPO_ROOT)


@pytest.fixture(scope="session")
def signals_csv(tmc_config) -> Path:
    return tmc_config.signals_csv


@pytest.fixture(scope="session")
def experiment_csv(tmc_config) -> Path:
    return tmc_config.experiment_csv


@pytest.fixture(scope="session")
def spg_csv(tmc_config) -> Path:
    return tmc_config.spg_csv


@pytest.fixture(scope="session")
def tmc_flag_meanings(tmc_config) -> dict:
    return tmc_config.flag_meanings
