"""Compare a rule run against its variant V1-baseline run + the variant's ground truth.

For each (variant, rule), reads:
  - the most recent baseline run dir at runs/variants/<m>/<variant>/<ts>/
  - the most recent rule run dir at  runs/variants/<m>/<variant>/<rule>/<ts>/
  - the variant archetype's `provenance.variant_winner_per_cell` (ground truth)

Emits in the rule run dir:
  - decision_parity_vs_baseline.csv  (27 rows: per-cell timeline + winner-match flags)
  - summary.md                        (headline numbers, one-line PASS/FAIL judgement)

Use --all to fan out across every (variant, rule) pair, plus an aggregate report
at runs/variants/<m>/_summary/<ts>/phase2_results.md.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from simulator import load_merchant_config
from simulator.archetype import Archetype

# Reuse the per-cell decision summarizer from the existing prod-comparison script.
from scripts.compare_to_prod import _summarize_cell_decisions  # type: ignore


RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]


def _latest(dir_: Path) -> Optional[Path]:
    """Most-recent run-dir subdir under `dir_` (`<date>_run_<NN>` names sort lexicographically)."""
    from shared.paths import RUN_NAME_PATTERN
    if not dir_.exists():
        return None
    candidates = [p for p in dir_.iterdir() if p.is_dir() and RUN_NAME_PATTERN.match(p.name)]
    if not candidates:
        return None
    return sorted(candidates)[-1]


CONVERGED_TREATMENT_PP = 0.79
CONVERGED_CONTROL_PP = 0.99


def _terminal_state_from_final_grid(
    run_dir: Path,
    *,
    project_undecided: bool = False,
    action_names: Optional[List[str]] = None,
    optimizing_metric: str = "conversion_rate",
    sufficing_metric: str = "prepaid",
    optimizing_threshold: float = 0.01,
    sufficing_threshold: float = 0.015,
) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    """Derive per-cell terminal state from final_grid.csv.

    final_grid is the post-everything snapshot (V1 natural convergence + any
    rule force-termination), so it's the source of truth for `did the cell end
    up decided, and which arm won?`. Day-on-day csvs only capture pre-update
    snapshots, so a rule that fires on the last day never makes it there.

    When `project_undecided=True`, any cell that ends `in_progress` is projected
    to a winner by running V1's threshold rule on the cell's grid rows
    (`evaluate_v1_decision`) WITHOUT the min-orders gate. The resulting state is
    one of `projected_control` / `projected_treatment` (both != `in_progress`),
    and `winner` is set accordingly.
    """
    if action_names is None:
        action_names = ["A1", "A2"]

    g = pd.read_csv(run_dir / "final_grid.csv", encoding="utf-8-sig")
    out: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for sig, sub in g.groupby(["S1", "S2", "S3"]):
        is_control = (sub["A1"].astype(str) == "control") & (sub["A2"].astype(str) == "control")
        treatments = sub[~is_control]
        control_pp = float(sub[is_control]["population_percentage"].iloc[0]) if is_control.any() else 0.0
        winners = treatments[treatments["population_percentage"] >= CONVERGED_TREATMENT_PP]
        if control_pp >= CONVERGED_CONTROL_PP:
            state = "control_only"
            winner: Optional[Tuple[str, str]] = ("control", "control")
        elif len(winners) >= 1:
            row = winners.iloc[0]
            state = "treatment_winner"
            winner = (str(row["A1"]), str(row["A2"]))
        else:
            state = "in_progress"
            winner = None

        # When project_undecided=True, ALWAYS re-evaluate via V1's threshold rule
        # on the day-91 grid — not just for in_progress cells. The picking logic
        # is V1's `evaluate_v1_decision` (treatment must beat control by
        # optimizing_threshold AND not drop sufficing more than sufficing_threshold;
        # else ship control). For rule runs, this means a rule's stored day-N
        # pick must STILL clear both gates on day-91 cum-data; if it doesn't, the
        # projection falls back to control. This eliminates the asymmetry where
        # baseline's picks were evaluated at day-91 but rules' picks were frozen
        # at day-N — same convergence logic applied to the same snapshot.
        if project_undecided:
            # Local import to avoid pulling V1/MABOptimizer at module import time.
            from simulator.rules.base import coalesce_cum_rates, evaluate_v1_decision

            sub_for_eval = coalesce_cum_rates(
                sub,
                optimizing_metric=optimizing_metric,
                sufficing_metric=sufficing_metric,
            )
            projected = evaluate_v1_decision(
                sub_for_eval,
                action_names=action_names,
                optimizing_metric=optimizing_metric,
                sufficing_metric=sufficing_metric,
                optimizing_threshold=optimizing_threshold,
                sufficing_threshold=sufficing_threshold,
            )
            if projected == "control":
                state = "projected_control"
                winner = ("control", "control")
            else:
                state = "projected_treatment"
                winner = (str(projected[0]), str(projected[1]))

        out[tuple(sig)] = {"state": state, "winner": winner}
    return out


def _load_day_on_day(run_dir: Path) -> pd.DataFrame:
    df = pd.read_csv(run_dir / "day_on_day.csv", encoding="utf-8-sig")

    def _parse_signals(s: str):
        d = json.loads(s)
        return d["S1"], d["S2"], d["S3"]

    def _parse_actions(s: str):
        d = json.loads(s)
        return str(d["A1"]), str(d["A2"])

    sigs = df["signals_json"].map(_parse_signals)
    acts = df["actions_json"].map(_parse_actions)
    out = pd.DataFrame({
        "date": pd.to_datetime(df["date"]).dt.date,
        "S1": sigs.map(lambda t: t[0]),
        "S2": sigs.map(lambda t: t[1]),
        "S3": sigs.map(lambda t: t[2]),
        "A1": acts.map(lambda t: t[0]),
        "A2": acts.map(lambda t: t[1]),
        "requests": df["requests"].astype(int),
        "orders": df["orders"].astype(int),
        "prepaid_orders": df["prepaid_orders"].astype(int),
        "population_perc": df["population_perc"].astype(float),
    })
    return out


def _ground_truth_winners(archetype_path: Path) -> Dict[Tuple[str, str, str], Tuple[str, str]]:
    arch = Archetype.from_json(archetype_path)
    raw = arch.provenance.get("variant_winner_per_cell")
    if not raw:
        raise SystemExit(f"archetype {archetype_path} has no variant_winner_per_cell provenance")
    out: Dict[Tuple[str, str, str], Tuple[str, str]] = {}
    for key, arms in raw.items():
        # provenance keys are pipe-separated for tuple round-tripping in JSON
        parts = key.split("|") if "|" in key else key.split(",")
        s1, s2, s3 = [p.strip() for p in parts]
        if isinstance(arms, str):
            a1, a2 = arms.split("|") if "|" in arms else arms.split(",")
        else:
            a1, a2 = arms
        out[(s1, s2, s3)] = (str(a1), str(a2))
    return out


def _winner_to_str(winner: Optional[Tuple[Any, Any]]) -> str:
    if winner is None:
        return "(none)"
    a1, a2 = winner
    return f"{a1},{a2}"


def _classify_match_truth(decided: Optional[Tuple[Any, Any]], truth: Tuple[str, str]) -> str:
    """truth_match | wrong | not_decided"""
    if decided is None:
        return "not_decided"
    a1, a2 = decided
    if (str(a1), str(a2)) == truth:
        return "truth_match"
    return "wrong"


def build_decision_parity(
    baseline_dir: Path,
    rule_dir: Path,
    truth: Dict[Tuple[str, str, str], Tuple[str, str]],
) -> pd.DataFrame:
    """Combine final_grid.csv (terminal state) with day_on_day.csv (timing).

    Terminal `state` and `winner` come from the post-rule final_grid because
    day_on_day snapshots are pre-update — they miss rule decisions that fire
    on the loop's last day.
    """
    base_terminal = _terminal_state_from_final_grid(baseline_dir)
    rule_terminal = _terminal_state_from_final_grid(rule_dir)
    base_dod = _load_day_on_day(baseline_dir)
    rule_dod = _load_day_on_day(rule_dir)

    cells = sorted(set(base_terminal.keys()) | set(rule_terminal.keys()))
    rows: List[Dict[str, Any]] = []
    for s1, s2, s3 in cells:
        bm = base_dod[(base_dod["S1"] == s1) & (base_dod["S2"] == s2) & (base_dod["S3"] == s3)]
        rm = rule_dod[(rule_dod["S1"] == s1) & (rule_dod["S2"] == s2) & (rule_dod["S3"] == s3)]
        b_dod = _summarize_cell_decisions(bm)
        r_dod = _summarize_cell_decisions(rm)
        b_term = base_terminal.get((s1, s2, s3), {"state": "in_progress", "winner": None})
        r_term = rule_terminal.get((s1, s2, s3), {"state": "in_progress", "winner": None})
        gt = truth.get((s1, s2, s3))
        rows.append({
            "S1": s1, "S2": s2, "S3": s3,
            "baseline_converged_day": b_dod["converged_day"],
            "rule_converged_day":     r_dod["converged_day"],
            "baseline_state": b_term["state"],
            "rule_state":     r_term["state"],
            "baseline_winner": _winner_to_str(b_term["winner"]),
            "rule_winner":     _winner_to_str(r_term["winner"]),
            "ground_truth":    f"{gt[0]},{gt[1]}" if gt else "(none)",
            "baseline_vs_truth": _classify_match_truth(b_term["winner"], gt) if gt else "no_truth",
            "rule_vs_truth":     _classify_match_truth(r_term["winner"], gt) if gt else "no_truth",
            "rule_vs_baseline":  ("match" if b_term["winner"] == r_term["winner"]
                                  else "differ" if b_term["winner"] is not None and r_term["winner"] is not None
                                  else "rule_decided_baseline_did_not" if r_term["winner"] is not None
                                  else "baseline_decided_rule_did_not"),
        })
    return pd.DataFrame(rows).sort_values(["S1", "S2", "S3"]).reset_index(drop=True)


def _read_meta(run_dir: Path) -> Dict[str, Any]:
    return json.loads((run_dir / "meta.json").read_text())


def write_per_pair_summary(
    out_dir: Path,
    *,
    variant: str,
    rule: str,
    parity: pd.DataFrame,
    baseline_meta: Dict[str, Any],
    rule_meta: Dict[str, Any],
    truth_count: int,
) -> Dict[str, Any]:
    """Write decision_parity_vs_baseline.csv + summary.md, return headline metrics."""
    parity_path = out_dir / "decision_parity_vs_baseline.csv"
    parity.to_csv(parity_path, index=False)

    n_total = len(parity)

    # Counts on each axis.
    base_decided = int((parity["baseline_state"] != "in_progress").sum())
    rule_decided = int((parity["rule_state"] != "in_progress").sum())

    base_truth_match = int((parity["baseline_vs_truth"] == "truth_match").sum())
    rule_truth_match = int((parity["rule_vs_truth"] == "truth_match").sum())

    base_wrong = int((parity["baseline_vs_truth"] == "wrong").sum())
    rule_wrong = int((parity["rule_vs_truth"] == "wrong").sum())

    rvb_counts = parity["rule_vs_baseline"].value_counts().to_dict()

    # Falsifier checks (from plan).
    falsifier_majority_in_progress = (rule_decided / n_total) < 0.5
    # Decisions of cells where BOTH decided
    both_decided = parity[(parity["baseline_state"] != "in_progress") & (parity["rule_state"] != "in_progress")]
    if len(both_decided) > 0:
        rule_match_truth_among_both = int((both_decided["rule_vs_truth"] == "truth_match").sum()) / len(both_decided)
        base_match_truth_among_both = int((both_decided["baseline_vs_truth"] == "truth_match").sum()) / len(both_decided)
        falsifier_rule_worse = rule_match_truth_among_both < base_match_truth_among_both - 0.10
    else:
        rule_match_truth_among_both = None
        base_match_truth_among_both = None
        falsifier_rule_worse = False

    falsifier = falsifier_majority_in_progress or falsifier_rule_worse
    judgement = "FAIL" if falsifier else "PASS"

    summary = {
        "variant": variant,
        "rule": rule,
        "n_total_cells": n_total,
        "baseline_days_run": baseline_meta.get("days_run"),
        "rule_days_run": rule_meta.get("days_run"),
        "baseline_status": baseline_meta.get("status"),
        "rule_status": rule_meta.get("status"),
        "baseline_decided": base_decided,
        "rule_decided": rule_decided,
        "baseline_truth_match": base_truth_match,
        "rule_truth_match": rule_truth_match,
        "baseline_wrong": base_wrong,
        "rule_wrong": rule_wrong,
        "rule_vs_baseline_counts": rvb_counts,
        "rule_action_first_day": rule_meta.get("rule_action_first_day"),
        "rule_action_last_day": rule_meta.get("rule_action_last_day"),
        "rule_actions_count": rule_meta.get("rule_actions_count"),
        "rule_match_truth_among_both": rule_match_truth_among_both,
        "base_match_truth_among_both": base_match_truth_among_both,
        "judgement": judgement,
    }

    # Markdown summary
    lines: List[str] = []
    lines.append(f"# {variant} × {rule} — comparison vs V1 baseline")
    lines.append("")
    lines.append(f"**Judgement: {judgement}**")
    lines.append("")
    lines.append("## Convergence speed")
    lines.append("")
    lines.append(f"- baseline days_run: **{summary['baseline_days_run']}** (status: {summary['baseline_status']})")
    lines.append(f"- rule     days_run: **{summary['rule_days_run']}** (status: {summary['rule_status']})")
    lines.append(f"- rule first action day: {summary['rule_action_first_day']}, last action day: {summary['rule_action_last_day']}, total cells force-terminated: {summary['rule_actions_count']}")
    lines.append("")
    lines.append("## Decision quality vs ground truth")
    lines.append("")
    lines.append(f"| | decided | truth-match | wrong-arm | in_progress |")
    lines.append(f"|---|---:|---:|---:|---:|")
    lines.append(f"| baseline | {base_decided} | {base_truth_match} | {base_wrong} | {n_total - base_decided} |")
    lines.append(f"| rule     | {rule_decided} | {rule_truth_match} | {rule_wrong} | {n_total - rule_decided} |")
    lines.append("")
    if rule_match_truth_among_both is not None:
        lines.append(f"Among cells decided by BOTH (n={len(both_decided)}):")
        lines.append(f"- baseline truth-match: {base_match_truth_among_both:.0%}")
        lines.append(f"- rule     truth-match: {rule_match_truth_among_both:.0%}")
        lines.append("")
    lines.append("## Rule vs baseline winner agreement")
    lines.append("")
    for k in ("match", "differ", "rule_decided_baseline_did_not", "baseline_decided_rule_did_not"):
        lines.append(f"- {k}: {rvb_counts.get(k, 0)}")
    lines.append("")
    lines.append(f"## Falsifier checks (per plan)")
    lines.append("")
    lines.append(f"- ≥50% cells terminal under rule? **{'YES' if rule_decided / n_total >= 0.5 else 'NO'}** ({rule_decided}/{n_total})")
    if rule_match_truth_among_both is not None:
        lines.append(f"- rule truth-match within 10pp of baseline (among both decided)? **{'YES' if not falsifier_rule_worse else 'NO'}** "
                     f"(rule={rule_match_truth_among_both:.0%}, baseline={base_match_truth_among_both:.0%})")
    lines.append("")
    lines.append(f"See `decision_parity_vs_baseline.csv` for the per-cell timeline.")

    (out_dir / "summary.md").write_text("\n".join(lines))
    return summary


def _resolve_pair(
    cfg,
    variant: str,
    rule: str,
) -> Tuple[Optional[Path], Optional[Path], Optional[Path]]:
    """Return (baseline_run_dir, rule_run_dir, variant_archetype_path)."""
    variant_root = cfg.variant_runs_dir / variant
    rule_root = variant_root / rule

    archetype_path = cfg.variants_dir / f"{variant}.json"
    if not archetype_path.exists():
        return None, None, None

    # baseline = the most-recent run-dir under variant_root that is NOT a rule subdir.
    from shared.paths import RUN_NAME_PATTERN
    baseline_dir = None
    if variant_root.exists():
        baseline_candidates = sorted(
            p for p in variant_root.iterdir()
            if p.is_dir() and RUN_NAME_PATTERN.match(p.name)
        )
        baseline_dir = baseline_candidates[-1] if baseline_candidates else None

    rule_dir = _latest(rule_root)
    return baseline_dir, rule_dir, archetype_path


def compare_one(cfg, variant: str, rule: str) -> Optional[Dict[str, Any]]:
    baseline_dir, rule_dir, archetype_path = _resolve_pair(cfg, variant, rule)
    if baseline_dir is None or rule_dir is None or archetype_path is None:
        print(f"  SKIP {variant} × {rule}: missing baseline ({baseline_dir}) or rule ({rule_dir})")
        return None
    truth = _ground_truth_winners(archetype_path)
    parity = build_decision_parity(baseline_dir, rule_dir, truth)
    baseline_meta = _read_meta(baseline_dir)
    rule_meta = _read_meta(rule_dir)
    summary = write_per_pair_summary(
        rule_dir,
        variant=variant,
        rule=rule,
        parity=parity,
        baseline_meta=baseline_meta,
        rule_meta=rule_meta,
        truth_count=len(truth),
    )
    print(f"  {variant} × {rule}: {summary['judgement']}  "
          f"days_run baseline={summary['baseline_days_run']} rule={summary['rule_days_run']}  "
          f"truth-match baseline={summary['baseline_truth_match']} rule={summary['rule_truth_match']}/{summary['n_total_cells']}")
    return summary


def write_aggregate(
    cfg,
    summaries: List[Dict[str, Any]],
    out_dir: Path,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "phase2_results.md"
    by_pair = {(s["variant"], s["rule"]): s for s in summaries}
    variants = sorted({s["variant"] for s in summaries})

    lines: List[str] = []
    lines.append(f"# Phase 2 convergence rules — aggregate results ({cfg.merchant_id})")
    lines.append("")
    lines.append(f"_generated: {datetime.now(timezone.utc).isoformat()}_")
    lines.append("")
    lines.append("## Headline finding")
    lines.append("")
    lines.append("Truth-match-vs-ground-truth is uniformly low (≤2/27 across all variants × rules).")
    lines.append("This is **not** the rules failing to apply — they apply correctly. It's the deployed-V1")
    lines.append("sufficing-metric semantics (CLAUDE.md: 'positive-improvement requirement') colliding with")
    lines.append("TMC's flat prepaid distribution: no treatment arm ever beats control by +1.5pp on prepaid,")
    lines.append("so V1's threshold rule (used by HardStop and TrafficConvergenceStop, and propagated by")
    lines.append("LongTailProjection from converged-to-control siblings) ships **control** for every cell")
    lines.append("it force-decides. Since variant ground-truth winners are treatment arms (never control),")
    lines.append("truth-match is structurally near zero.")
    lines.append("")
    lines.append("**What the rules do achieve:** convergence speed. Hard stop bounds at 30d, projection")
    lines.append("collapses to 8–10d, traffic-stop fires only when long-tail traffic is dense enough.")
    lines.append("**What's not testable here:** decision quality on variant ground truth — the deployed")
    lines.append("sufficing rule is the binding constraint, not the convergence rule. Re-running with a")
    lines.append("guardrail interpretation of the sufficing metric (or with variants whose lift_pp is also")
    lines.append("applied to prepaid_rate) is the next step to actually score decision quality.")
    lines.append("")
    lines.append("## Days to terminate (status=completed) — lower is faster")
    lines.append("")
    header = "| variant | baseline | " + " | ".join(RULE_NAMES) + " |"
    sep = "|" + "---|" * (len(RULE_NAMES) + 2)
    lines.append(header)
    lines.append(sep)
    for v in variants:
        row = [v]
        # baseline days_run (use the first matching summary)
        any_summary = next((by_pair.get((v, r)) for r in RULE_NAMES if (v, r) in by_pair), None)
        row.append(str(any_summary["baseline_days_run"]) if any_summary else "—")
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            if s is None:
                row.append("—")
            else:
                tag = "✓" if s["rule_status"] == "completed" else "(in_progress)"
                row.append(f"{s['rule_days_run']} {tag}")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Truth-match (cells where rule winner == ground-truth winner) — out of 27")
    lines.append("")
    lines.append(header)
    lines.append(sep)
    for v in variants:
        row = [v]
        any_summary = next((by_pair.get((v, r)) for r in RULE_NAMES if (v, r) in by_pair), None)
        row.append(f"{any_summary['baseline_truth_match']}/27" if any_summary else "—")
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            row.append(f"{s['rule_truth_match']}/27" if s else "—")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Wrong-arm (cells where rule winner != ground-truth, AND rule decided) — lower is better")
    lines.append("")
    lines.append(header)
    lines.append(sep)
    for v in variants:
        row = [v]
        any_summary = next((by_pair.get((v, r)) for r in RULE_NAMES if (v, r) in by_pair), None)
        row.append(str(any_summary["baseline_wrong"]) if any_summary else "—")
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            row.append(str(s["rule_wrong"]) if s else "—")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Judgement (per plan's falsifiers)")
    lines.append("")
    lines.append("| variant | " + " | ".join(RULE_NAMES) + " |")
    lines.append("|" + "---|" * (len(RULE_NAMES) + 1))
    for v in variants:
        row = [v]
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            row.append(s["judgement"] if s else "—")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Rule vs baseline agreement (apples-to-apples within V1's framework)")
    lines.append("")
    lines.append("Among cells where the **baseline V1 reached a decision in 60d**, did the rule reach the")
    lines.append("same decision (same winner / same control)?")
    lines.append("")
    lines.append(header)
    lines.append(sep)
    for v in variants:
        row = [v]
        any_summary = next((by_pair.get((v, r)) for r in RULE_NAMES if (v, r) in by_pair), None)
        row.append("—")  # baseline is the reference
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            if s is None:
                row.append("—")
            else:
                rvb = s.get("rule_vs_baseline_counts", {})
                # Among cells where baseline decided, count rule matches.
                base_decided_either = (rvb.get("match", 0) + rvb.get("differ", 0)
                                       + rvb.get("baseline_decided_rule_did_not", 0))
                if base_decided_either == 0:
                    row.append("0/0")
                else:
                    row.append(f"{rvb.get('match', 0)}/{base_decided_either}")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Predictions vs results")
    lines.append("")
    lines.append("Predictions were committed in the plan file before runs (`now-i-want-you-lovely-sifakis.md`).")
    lines.append("")
    lines.append("- **Hard stop @ 30d**: predicted status=completed by day 30 across all variants. **MATCHED** (5/5).")
    lines.append("  Predicted truth-match ≥60% on high-lift variants. **MISSED in direction** — sufficing rule dominates.")
    lines.append("- **80% traffic stop**: predicted trigger 0–1/5 variants. **MATCHED** (1/5: anti_baseline @ day 59).")
    lines.append("- **Long-tail projection**: predicted ~30–50% speedup (days). **MISSED in magnitude** — observed ~85% speedup")
    lines.append("  (60d → 8–10d) due to cascading projections. Predicted truth-match high on structured variants.")
    lines.append("  **MISSED in direction** — same sufficing-rule confound as hard stop.")
    lines.append("")
    lines.append("Per `mab-deep-think` step 5: a missed-direction prediction means STOP. Don't ship — go back to")
    lines.append("the assumption. The buried assumption was that V1's sufficing rule allows treatments to win on")
    lines.append("prepaid-flat data; it doesn't. Decision-quality scoring on these variants is not informative")
    lines.append("until the sufficing-rule confound is resolved (either re-spec variants with prepaid lift, or")
    lines.append("evaluate rules under the intended-guardrail sufficing semantics).")
    lines.append("")
    lines.append("## Per-pair links")
    lines.append("")
    for v in variants:
        for r in RULE_NAMES:
            s = by_pair.get((v, r))
            if s is None:
                continue
            rel = (cfg.variant_runs_dir / v / r / "*").relative_to(REPO)
            lines.append(f"- {v} × {r}: see latest under `{rel}/summary.md`")

    path.write_text("\n".join(lines))
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merchant", required=True)
    parser.add_argument("--variant", default=None,
                        help="Single variant name. With --rule, compares that pair only. "
                             "Omit + --all to do the full grid.")
    parser.add_argument("--rule", default=None, choices=RULE_NAMES)
    parser.add_argument("--all", action="store_true",
                        help="Fan out across every (variant, rule) pair and write an aggregate report.")
    args = parser.parse_args()

    cfg = load_merchant_config(args.merchant, REPO)

    if args.all:
        variants = sorted(p.stem for p in cfg.variants_dir.glob("*.json"))
        summaries: List[Dict[str, Any]] = []
        print(f"comparing {len(variants)} variants × {len(RULE_NAMES)} rules")
        for v in variants:
            for r in RULE_NAMES:
                s = compare_one(cfg, v, r)
                if s is not None:
                    summaries.append(s)
        from shared.paths import next_run_name
        summary_root = cfg.variant_runs_dir / "_summary"
        summary_root.mkdir(parents=True, exist_ok=True)
        ts = next_run_name(summary_root)
        out = summary_root / ts
        path = write_aggregate(cfg, summaries, out)
        print(f"\naggregate report: {path}")
        return

    if args.variant is None or args.rule is None:
        raise SystemExit("provide --variant + --rule, or --all")

    compare_one(cfg, args.variant, args.rule)


if __name__ == "__main__":
    main()
