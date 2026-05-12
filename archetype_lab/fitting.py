from pathlib import Path
from typing import List, Tuple, Dict, Iterable, Optional
from datetime import datetime, date
import numpy as np
import pandas as pd
import json as _json
from shared.archetype_schema import (
    Cell, Action, ActionToken, SignalActionTruth, ActionTruth, Archetype, NormalParams,
)


def _parse_action_token(v) -> ActionToken:
    """Preserve the literal string 'control'; coerce numeric tokens to int."""
    s = str(v).strip()
    return s if s == "control" else int(s)


def _parse_actions(s: str) -> Action:
    d = _json.loads(s)
    return (_parse_action_token(d["A1"]), _parse_action_token(d["A2"]))


def _parse_signals(s: str) -> Cell:
    d = _json.loads(s)
    return (d["S1"], d["S2"], d["S3"])


def _to_normal(values: List[float]) -> NormalParams:
    """Mean + sample std (ddof=1) of a per-day series. Single-value series gets std=0."""
    arr = np.asarray(values, dtype=float)
    if len(arr) == 0:
        return NormalParams(mean=0.0, std=0.0)
    if len(arr) == 1:
        return NormalParams(mean=float(arr[0]), std=0.0)
    return NormalParams(mean=float(arr.mean()), std=float(arr.std(ddof=1)))


def _read_experiment_csv(
    path: Path,
    usecols: List[str],
    experiment_end_date: Optional[date] = None,
) -> pd.DataFrame:
    """utf-8-sig handles the BOM at the head of tmc_signal_action_day_on_day.csv.

    If experiment_end_date is given, drops rows whose date is after the cutoff.
    Used to ignore the post-Mar-31 padded rows in the TMC prod file (where the same
    135 rows appear identically every day from Apr 3 onwards).
    """
    cols = list(usecols)
    if experiment_end_date is not None and "date" not in cols:
        cols.append("date")
    df = pd.read_csv(path, encoding="utf-8-sig", usecols=cols)
    if experiment_end_date is not None:
        df = df[pd.to_datetime(df["date"]).dt.date <= experiment_end_date]
        if "date" not in usecols:
            df = df.drop(columns=["date"])
    return df


def overlap_dates(
    signals_csv: Path,
    experiment_csv: Path,
    experiment_end_date: Optional[date] = None,
) -> List[date]:
    """Days present in BOTH the signals csv and the experiment csv (post-cutoff if any)."""
    sig = pd.read_csv(signals_csv, usecols=["created_at"])
    sig_dates = set(pd.to_datetime(sig["created_at"]).dt.date.unique())
    exp = _read_experiment_csv(experiment_csv, ["date"], experiment_end_date=experiment_end_date)
    exp_dates = set(pd.to_datetime(exp["date"]).dt.date.unique())
    return sorted(sig_dates & exp_dates)


def _daily_totals_series(signals_csv: Path, dates: Iterable[date]) -> List[int]:
    """Per-day total merchant requests over the supplied overlap window (raw series)."""
    df = pd.read_csv(signals_csv, usecols=["created_at"])
    df["date"] = pd.to_datetime(df["created_at"]).dt.date
    dates = list(dates)
    df = df[df["date"].isin(dates)]
    counts = df.groupby("date").size().reindex(dates, fill_value=0)
    return [int(c) for c in counts.tolist()]


def fit_daily_totals(signals_csv: Path, dates: Iterable[date]) -> NormalParams:
    """Mean + std of per-day total merchant requests over the overlap window."""
    return _to_normal(_daily_totals_series(signals_csv, dates))


def _empirical_aggregate_metrics(
    experiment_csv: Path,
    experiment_end_date: Optional[date] = None,
) -> Tuple[float, float]:
    """Total CR and prepaid_rate over the experiment window (sum-numerator / sum-denominator)."""
    df = _read_experiment_csv(
        experiment_csv, ["requests", "orders", "prepaid_orders"],
        experiment_end_date=experiment_end_date,
    )
    df = df[df["requests"] > 0]
    total_req = float(df["requests"].sum())
    total_ord = float(df["orders"].sum())
    total_pre = float(df["prepaid_orders"].sum())
    cr = total_ord / total_req if total_req else 0.0
    prepaid_rate = total_pre / total_ord if total_ord else 0.0
    return cr, prepaid_rate


def _daily_cr_series(
    experiment_csv: Path,
    dates: Iterable[date],
    experiment_end_date: Optional[date] = None,
) -> List[float]:
    """Per-day aggregate CR (sum_orders / sum_requests across all cells & arms)
    over the overlap window. Days with zero requests get CR=0.0."""
    df = _read_experiment_csv(
        experiment_csv, ["date", "requests", "orders"],
        experiment_end_date=experiment_end_date,
    )
    df["date"] = pd.to_datetime(df["date"]).dt.date
    dates = list(dates)
    df = df[df["date"].isin(set(dates))]
    g = (
        df.groupby("date").agg(requests=("requests", "sum"), orders=("orders", "sum"))
        .reindex(dates)
    )
    cr = (g["orders"] / g["requests"].replace(0, pd.NA)).fillna(0.0)
    return [float(x) for x in cr.tolist()]


def _funnel_rates_series(
    signals_csv: Path,
    experiment_csv: Path,
    dates: Iterable[date],
    experiment_end_date: Optional[date] = None,
) -> Tuple[List[float], List[float]]:
    """Per-day P(signals_populated|total) and P(eligible|signals_populated) raw series."""
    dates = list(dates)
    sig = pd.read_csv(signals_csv, usecols=["created_at", "ltv_processed"])
    sig["date"] = pd.to_datetime(sig["created_at"]).dt.date
    sig = sig[sig["date"].isin(dates)]

    total = sig.groupby("date").size().reindex(dates, fill_value=0)
    populated = (
        sig[sig["ltv_processed"].notna()]
        .groupby("date").size()
        .reindex(dates, fill_value=0)
    )

    exp = _read_experiment_csv(
        experiment_csv, ["date", "requests"], experiment_end_date=experiment_end_date
    )
    exp["date"] = pd.to_datetime(exp["date"]).dt.date
    eligible = exp.groupby("date")["requests"].sum().reindex(dates, fill_value=0)

    p_sig = (populated / total.replace(0, pd.NA)).fillna(0.0).tolist()
    p_elig = (eligible / populated.replace(0, pd.NA)).fillna(0.0).tolist()
    return p_sig, p_elig


def fit_funnel_rates(
    signals_csv: Path,
    experiment_csv: Path,
    dates: Iterable[date],
    experiment_end_date: Optional[date] = None,
) -> Tuple[NormalParams, NormalParams]:
    """Mean + std of (P(signals_populated|total), P(eligible|signals_populated)) per day."""
    p_sig, p_elig = _funnel_rates_series(
        signals_csv, experiment_csv, dates, experiment_end_date=experiment_end_date,
    )
    return _to_normal(p_sig), _to_normal(p_elig)


def fit_joint_cell_pmf(
    experiment_csv: Path,
    experiment_end_date: Optional[date] = None,
) -> Dict[Cell, float]:
    """Joint PMF over (S1, S2, S3) cells normalized from requests per cell (across all action arms incl. control)."""
    df = _read_experiment_csv(
        experiment_csv, ["signals_json", "requests"],
        experiment_end_date=experiment_end_date,
    )
    df = df[df["requests"] > 0]
    df["cell"] = df["signals_json"].map(_parse_signals)
    counts = df.groupby("cell")["requests"].sum()
    total = counts.sum()
    return {k: float(v) / total for k, v in counts.items()}


def fit_merchant_wide_action_truth(
    experiment_csv: Path,
    experiment_end_date: Optional[date] = None,
) -> Dict[Action, ActionTruth]:
    """Merchant-wide CR + prepaid rates per action (5 entries: 4 treatment + 1 control)."""
    df = _read_experiment_csv(
        experiment_csv, ["actions_json", "requests", "orders", "prepaid_orders"],
        experiment_end_date=experiment_end_date,
    )
    df = df[df["requests"] > 0]
    df["action"] = df["actions_json"].map(_parse_actions)
    g = df.groupby("action").agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
        prepaid=("prepaid_orders", "sum"),
    )
    out: Dict[Action, ActionTruth] = {}
    for action, row in g.iterrows():
        cr = float(row["orders"]) / float(row["requests"])
        prepaid_rate = (
            float(row["prepaid"]) / float(row["orders"]) if row["orders"] else 0.0
        )
        out[action] = ActionTruth(cr=cr, prepaid_rate=prepaid_rate)
    return out


def fit_signal_marginals(
    experiment_csv: Path,
    flag_meanings: Dict[str, str],
    experiment_end_date: Optional[date] = None,
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    """Per-signal marginal PMF and CR, keyed by signal *name* (flag_meaning value).

    For each of S1/S2/S3:
      - PMF over its values, normalized to sum to 1.0 (weighted by requests).
      - Average CR per value, weighted by orders/requests across all rows where
        that signal takes that value (marginalizing over the other two signals
        and across all action arms).

    Returns (signal_marginal_pmf, signal_cr_marginal). Both keyed by the signal's
    flag_meaning (e.g., "high_aov_perc_processed") rather than position ("S1"),
    so the result is portable across merchants when aggregating into a library.
    """
    df = _read_experiment_csv(
        experiment_csv,
        ["signals_json", "requests", "orders"],
        experiment_end_date=experiment_end_date,
    )
    df = df[df["requests"] > 0].copy()
    parsed = df["signals_json"].map(_parse_signals)
    df["S1"] = parsed.map(lambda t: t[0])
    df["S2"] = parsed.map(lambda t: t[1])
    df["S3"] = parsed.map(lambda t: t[2])

    pmf: Dict[str, Dict[str, float]] = {}
    cr: Dict[str, Dict[str, float]] = {}
    for pos in ("S1", "S2", "S3"):
        signal_name = flag_meanings.get(pos, pos)
        g = df.groupby(pos).agg(
            requests=("requests", "sum"),
            orders=("orders", "sum"),
        )
        total_req = g["requests"].sum()
        pmf[signal_name] = {
            str(value): float(row["requests"]) / total_req
            for value, row in g.iterrows()
        }
        cr[signal_name] = {
            str(value): (float(row["orders"]) / float(row["requests"])
                         if row["requests"] else 0.0)
            for value, row in g.iterrows()
        }
    return pmf, cr


def fit_signal_action_truth(
    experiment_csv: Path,
    merchant_wide: Dict[Action, ActionTruth],
    prior_strength: float = 0.0,
    experiment_end_date: Optional[date] = None,
) -> Dict[Tuple[Cell, Action], SignalActionTruth]:
    """Per-(cell, action) CR + prepaid rates from the merchant's own data.

    Default behavior (prior_strength=0): empirical CR for any pair with n>=1
    requests, merchant-wide fallback for n=0. This preserves cell-to-cell
    variance — important for testing convergence on long-tail signals where
    real merchants have non-trivial heterogeneity that smoothing erases.

    Increase `prior_strength` to apply Beta-Binomial shrinkage toward
    merchant-wide:

        cr_post      = (orders  + prior_strength * mw.cr)          / (n_requests + prior_strength)
        prepaid_post = (prepaid + prior_strength * mw.prepaid_rate) / (orders     + prior_strength)

    historical_weight = n_requests / (n_requests + prior_strength) at default
    prior is binary: 1.0 for observed pairs, 0.0 for n=0.

    Returns 27 cells × len(merchant_wide) arms entries, including ('control','control').
    """
    df = _read_experiment_csv(
        experiment_csv,
        ["signals_json", "actions_json", "requests", "orders", "prepaid_orders"],
        experiment_end_date=experiment_end_date,
    )
    df = df[df["requests"] > 0]
    df["cell"] = df["signals_json"].map(_parse_signals)
    df["action"] = df["actions_json"].map(_parse_actions)
    g = df.groupby(["cell", "action"]).agg(
        requests=("requests", "sum"),
        orders=("orders", "sum"),
        prepaid=("prepaid_orders", "sum"),
    )
    agg = {idx: row for idx, row in g.iterrows()}
    out: Dict[Tuple[Cell, Action], SignalActionTruth] = {}
    cells = sorted({c for c, _ in agg.keys()})
    actions = sorted(merchant_wide.keys(), key=lambda a: (str(a[0]), str(a[1])))
    for cell in cells:
        for action in actions:
            row = agg.get((cell, action))
            n = int(row["requests"]) if row is not None else 0
            orders = int(row["orders"]) if row is not None else 0
            prepaid = int(row["prepaid"]) if row is not None else 0
            mw = merchant_wide[action]
            if n == 0:
                cr_post = mw.cr
                prepaid_post = mw.prepaid_rate
                historical_weight = 0.0
            else:
                denom = n + prior_strength
                cr_post = (orders + prior_strength * mw.cr) / denom
                prepaid_denom = orders + prior_strength
                prepaid_post = (
                    (prepaid + prior_strength * mw.prepaid_rate) / prepaid_denom
                    if prepaid_denom > 0 else mw.prepaid_rate
                )
                historical_weight = n / denom
            out[(cell, action)] = SignalActionTruth(
                cr=float(cr_post),
                prepaid_rate=float(prepaid_post),
                n_requests=n,
                historical_weight=float(historical_weight),
            )
    return out


def fit_archetype(
    merchant_id: int,
    merchant_name: str,
    signals_csv: Path,
    experiment_csv: Path,
    flag_meanings: Dict[str, str],
    prior_strength: float = 0.0,
    experiment_end_date: Optional[date] = None,
) -> Archetype:
    """Compose the fitter helpers into a single Archetype.

    experiment_end_date caps which rows of the experiment csv are used. Dates
    after the cutoff are excluded — needed when the source file pads later days
    with identical static rows (as TMC's prod export does after Mar 31).

    The original per-day series for total volume + funnel rates is preserved
    in `provenance` so a future refit to a different distribution family does
    not need to re-read source CSVs.
    """
    dates = overlap_dates(signals_csv, experiment_csv, experiment_end_date)
    if not dates:
        raise ValueError(
            f"No overlapping dates between {signals_csv} and {experiment_csv}"
        )
    totals_series = _daily_totals_series(signals_csv, dates)
    p_sig_series, p_elig_series = _funnel_rates_series(
        signals_csv, experiment_csv, dates, experiment_end_date=experiment_end_date,
    )
    cr_series = _daily_cr_series(
        experiment_csv, dates, experiment_end_date=experiment_end_date,
    )
    agg_cr, agg_prepaid = _empirical_aggregate_metrics(
        experiment_csv, experiment_end_date=experiment_end_date,
    )
    pmf = fit_joint_cell_pmf(experiment_csv, experiment_end_date=experiment_end_date)
    mwt = fit_merchant_wide_action_truth(
        experiment_csv, experiment_end_date=experiment_end_date,
    )
    sat = fit_signal_action_truth(
        experiment_csv, merchant_wide=mwt, prior_strength=prior_strength,
        experiment_end_date=experiment_end_date,
    )
    sig_pmf, sig_cr = fit_signal_marginals(
        experiment_csv, flag_meanings, experiment_end_date=experiment_end_date,
    )
    return Archetype(
        merchant_id=merchant_id,
        merchant_name=merchant_name,
        flag_meanings=dict(flag_meanings),
        daily_total_requests=_to_normal(totals_series),
        daily_signal_population_rate=_to_normal(p_sig_series),
        daily_eligible_among_populated_rate=_to_normal(p_elig_series),
        joint_cell_pmf=pmf,
        signal_marginal_pmf=sig_pmf,
        signal_cr_marginal=sig_cr,
        signal_action_truth=sat,
        merchant_wide_action_truth=mwt,
        provenance={
            "fit_timestamp": datetime.utcnow().isoformat(),
            "signals_csv": str(signals_csv),
            "experiment_csv": str(experiment_csv),
            "prior_strength": prior_strength,
            "overlap_start": str(dates[0]),
            "overlap_end": str(dates[-1]),
            "n_overlap_days": len(dates),
            "n_arms_per_cell": len(mwt),
            "experiment_end_date": str(experiment_end_date) if experiment_end_date else None,
            "fitted_from_history": True,
            "empirical_daily_total": list(totals_series),
            "empirical_daily_signal_population_rate": list(p_sig_series),
            "empirical_daily_eligible_rate": list(p_elig_series),
            "empirical_daily_cr": list(cr_series),
            "empirical_aggregate_cr": agg_cr,
            "empirical_aggregate_prepaid_rate": agg_prepaid,
        },
    )
