from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Tuple, Union
import json
from pathlib import Path

ARCHETYPE_SCHEMA_VERSION = "1.0"

Cell = Tuple[str, str, str]                      # e.g. ("L", "L", "M")
ActionToken = Union[int, str]                    # 0, 1, or "control"
Action = Tuple[ActionToken, ActionToken]         # e.g. (1, 0) or ("control", "control")


def _parse_action_token(s: str) -> ActionToken:
    return s if s == "control" else int(s)


@dataclass
class NormalParams:
    """Mean/std for a per-day quantity. Generator draws Normal(mean, std)."""
    mean: float
    std: float


@dataclass
class SignalActionTruth:
    """Posterior CR + prepaid rate for a (cell, action) pair after Beta-Binomial shrinkage.

    `historical_weight = n_requests / (n_requests + prior_strength)`. Pairs with lots
    of own data have weight near 1; sparse pairs shrink toward merchant-wide.
    """
    cr: float
    prepaid_rate: float
    n_requests: int
    historical_weight: float


@dataclass
class ActionTruth:
    cr: float
    prepaid_rate: float


def _encode_key(k):
    """tuple -> '|'-joined string for JSON-safe dict keys."""
    if isinstance(k, tuple):
        return "|".join(_encode_key(x) for x in k)
    return str(k)


def _decode_cell_key(s: str) -> Cell:
    parts = s.split("|")
    assert len(parts) == 3
    return (parts[0], parts[1], parts[2])


def _decode_action_key(s: str) -> Action:
    a1, a2 = s.split("|")
    return (_parse_action_token(a1), _parse_action_token(a2))


def _decode_signal_action_key(s: str) -> Tuple[Cell, Action]:
    s1, s2, s3, a1, a2 = s.split("|")
    return ((s1, s2, s3), (_parse_action_token(a1), _parse_action_token(a2)))


class _ArchetypeMixin:
    def to_json(self: "Archetype", path: Path) -> None:
        payload = {
            "schema_version": self.schema_version,
            "merchant_id": self.merchant_id,
            "merchant_name": self.merchant_name,
            "flag_meanings": dict(self.flag_meanings),
            "daily_total_requests": asdict(self.daily_total_requests),
            "daily_signal_population_rate": asdict(self.daily_signal_population_rate),
            "daily_eligible_among_populated_rate": asdict(self.daily_eligible_among_populated_rate),
            "joint_cell_pmf": {_encode_key(k): v for k, v in self.joint_cell_pmf.items()},
            "signal_marginal_pmf": {
                sig: dict(values) for sig, values in self.signal_marginal_pmf.items()
            },
            "signal_cr_marginal": {
                sig: dict(values) for sig, values in self.signal_cr_marginal.items()
            },
            "signal_action_truth": {
                _encode_key(k): asdict(v) for k, v in self.signal_action_truth.items()
            },
            "merchant_wide_action_truth": {
                _encode_key(k): asdict(v) for k, v in self.merchant_wide_action_truth.items()
            },
            "provenance": self.provenance,
        }
        Path(path).write_text(json.dumps(payload, indent=2))

    @classmethod
    def from_json(cls, path: Path) -> "Archetype":
        d = json.loads(Path(path).read_text())
        return cls(
            schema_version=d.get("schema_version", "1.0"),
            merchant_id=d["merchant_id"],
            merchant_name=d["merchant_name"],
            flag_meanings=d.get("flag_meanings", {}),
            daily_total_requests=NormalParams(**d["daily_total_requests"]),
            daily_signal_population_rate=NormalParams(**d["daily_signal_population_rate"]),
            daily_eligible_among_populated_rate=NormalParams(**d["daily_eligible_among_populated_rate"]),
            joint_cell_pmf={_decode_cell_key(k): v for k, v in d["joint_cell_pmf"].items()},
            signal_marginal_pmf={
                sig: dict(values) for sig, values in d.get("signal_marginal_pmf", {}).items()
            },
            signal_cr_marginal={
                sig: dict(values) for sig, values in d.get("signal_cr_marginal", {}).items()
            },
            signal_action_truth={
                _decode_signal_action_key(k): SignalActionTruth(**v)
                for k, v in d["signal_action_truth"].items()
            },
            merchant_wide_action_truth={
                _decode_action_key(k): ActionTruth(**v)
                for k, v in d["merchant_wide_action_truth"].items()
            },
            provenance=d.get("provenance", {}),
        )


@dataclass
class Archetype(_ArchetypeMixin):
    """Per-merchant fitted parameters.

    Cells are kept as positional tuples (S1, S2, S3) for compactness, but the
    archetype carries flag_meanings so per-position labels can be resolved to
    their semantic signal name (e.g., S1 -> "high_aov_perc_processed"). This
    matters when aggregating across merchants in a SignalLibrary, where signals
    are keyed by name rather than position.

    Daily volume and funnel rates are summarized as Normal(mean, std). The
    original per-day series is preserved in `provenance` under
    `empirical_daily_total`, `empirical_daily_signal_population_rate`, and
    `empirical_daily_eligible_rate` so a future refit to a different
    distribution family (LogNormal, Negative Binomial, Beta) does not need to
    re-read source CSVs.
    """
    merchant_id: int
    merchant_name: str
    flag_meanings: Dict[str, str]
    daily_total_requests: NormalParams
    daily_signal_population_rate: NormalParams
    daily_eligible_among_populated_rate: NormalParams
    joint_cell_pmf: Dict[Cell, float]
    signal_marginal_pmf: Dict[str, Dict[str, float]]   # {signal_name: {value: prob}}
    signal_cr_marginal: Dict[str, Dict[str, float]]    # {signal_name: {value: avg CR}}
    signal_action_truth: Dict[Tuple[Cell, Action], SignalActionTruth]
    merchant_wide_action_truth: Dict[Action, ActionTruth]
    provenance: Dict[str, Any] = field(default_factory=dict)
    schema_version: str = ARCHETYPE_SCHEMA_VERSION

    def fidelity_summary(self) -> Dict[str, float]:
        """How much of this archetype's signal-action grid is grounded in real data.

        Returns:
          - n_signal_action_pairs: total pairs (typically 27 cells * 5 arms = 135)
          - weighted_historical_fraction: Σ(weight × n_requests) / Σ(n_requests).
            1.0 means every request was observed; 0.0 means everything came from
            the prior.
          - low_weight_pairs: count of pairs with historical_weight < 0.3
          - low_weight_traffic_share: traffic share of those low-weight pairs
        """
        pairs = list(self.signal_action_truth.values())
        n_pairs = len(pairs)
        total_req = sum(p.n_requests for p in pairs)
        if total_req == 0:
            weighted = 0.0
            low_weight_share = 0.0
        else:
            weighted = sum(p.historical_weight * p.n_requests for p in pairs) / total_req
        low_weight = [p for p in pairs if p.historical_weight < 0.3]
        low_weight_req = sum(p.n_requests for p in low_weight)
        low_weight_share = low_weight_req / total_req if total_req else 0.0
        return {
            "n_signal_action_pairs": n_pairs,
            "weighted_historical_fraction": float(weighted),
            "low_weight_pairs": len(low_weight),
            "low_weight_traffic_share": float(low_weight_share),
        }
