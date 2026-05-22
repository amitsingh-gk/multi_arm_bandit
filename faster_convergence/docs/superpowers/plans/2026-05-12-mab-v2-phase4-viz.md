# MAB_V2 Compartmentalization — Phase 4: `viz/`, scoring split, index, smoke

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the `viz/` package. Split the comparison scripts into pure-math (`evaluation/scoring.py`) + rendering (`viz/*_card.py`). Build the three diagnostic cards (`archetype_card.html`, `simulation_card.html`, `rule_eval_card.html`) plus the cross-variant comparison card. Activate `runs/index.csv`. Add `evaluation/cli/score.py` (idempotent rescore) and `evaluation/cli/rebuild_index.py` (one-time backfill). Add the smoke test. Delete `scripts/` entirely.

**Architecture:** Compartment-3 stands up. Each compartment's CLI calls its scoring math (in `evaluation/scoring.py`) and then the appropriate viz card (`viz.<step>_card.render(...)`). Viz imports only from `shared/` — no imports from `archetype_lab/` or `evaluation/`. Cards consume file artifacts (JSON / CSV) via `shared/run_schema.py` validators.

**Prerequisite:** Phase 3 PR is merged.

**Tech additions:** `plotly` (charts in HTML; `pip install plotly`), `filelock` (concurrent index appends; `pip install filelock`).

**Verification gate:** `pytest -q` (~75+ tests including new viz + scoring + smoke). Each of the three card commands produces a valid `.html` file. `runs/index.csv` exists with rows for the new runs. `tests/test_smoke.py` passes end-to-end.

**Spec reference:** §1 (full §1), §2 (splits + new files), §3 (`runs/index.csv` + cards), §4 Phase 4, §5 (viz tests + schema versioning).

---

## Status note (2026-05-12): partial side-slice landed out-of-band

A subset of this plan was implemented ahead of schedule to unblock a user-facing visualization request. The slice **does not follow the plan strictly** — no TDD-first, no scoring split into `evaluation/`, no `viz/components/` decomposition, and no `scripts/` deletion. Specifically:

**Done by the side-slice (not in plan-strict form):**
- Task 1 Step 1: plotly is installed locally (5.18.0).
- Task 1 Step 2: `plotly>=5.0` added to `pyproject.toml` `[project] dependencies`. `filelock` is NOT added (no `runs/index.csv` work yet).
- Task 1 Step 3 (partial): created `viz/__init__.py`, `viz/cli/__init__.py`, `viz/tests/__init__.py`. `viz/components/__init__.py` was NOT created — chart helpers are in a single `viz/_chart_utils.py` instead.
- Task 3 (alternate form): chart helpers exist as `viz/_chart_utils.py` (`bar_with_baseline`, `scatter_tradeoff`, `heatmap_27cells`, `decision_parity_table`, `figure_to_html_chunk`, `wrap_html`, `headline_block`). The five-file `viz/components/` split called for here was not followed. If you want plan-strict compliance, refactor `_chart_utils.py` into the components/ structure.
- Task 7 Steps 5–6 (alternate form): `viz/rule_eval_card.py` + `viz/cli/rule_eval_card.py` exist, reading directly from `runs/variants/<m>/<v>/<rule>/<ts>/` and importing parity/aggregate math directly from `scripts/compare_rule_to_baseline.py` and `scripts/rule_performance.py`. The scoring split (Task 7 Steps 1–4) was NOT done, and `scripts/compare_rule_to_baseline.py` was NOT deleted.
- Task 8 Steps 1–3 (alternate form): `viz/variant_comparison_card.py` + CLI + test exist. The obsolete scripts (`scripts/rule_performance.py`, `scripts/variant_comparison.py`) were NOT deleted.

**New, not in plan:**
- `viz/merchant_leaderboard_card.py` + CLI + test — per-merchant cross-rule leaderboard with its own aggregator (`collect_pair_metrics`, `aggregate_metrics`). Added because the user explicitly wanted a per-merchant cross-rule view. If you want it absorbed into the plan, slot it as a new Task between current 8 and 9, or fold it into Task 8.

**Still pending (full Phase 4):**
- Task 2: `shared/run_schema.py`
- Task 4: `viz/archetype_card.py` + CLI
- Task 5: wire `fit.py` / `make_variants.py` to auto-render archetype cards
- Task 6: split `compare_to_prod.py` into `evaluation/scoring.py` + `viz/simulation_card.py`
- Task 7 Steps 1–4 + 7–10: scoring split for rule eval, delete obsolete script
- Task 8 Steps 4–6: delete obsolete scripts, commit
- Task 9: `runs/index.csv` activation
- (and any tasks after 9 in this file)
- The Phase 3 prerequisite (`evaluation/` package, runner+rules move) is also still pending.

Test count after the side-slice: 98 (was 81 before).

---

### Task 1: Scaffold `viz/` skeleton + install new dependencies

**Files:**
- Create: `viz/__init__.py`
- Create: `viz/cli/__init__.py`
- Create: `viz/components/__init__.py`
- Create: `viz/tests/__init__.py`
- Create: `viz/tests/fixtures/` (empty dir)
- Modify: `pyproject.toml` (add plotly + filelock to dependencies)

- [ ] **Step 1: Install new deps locally**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
pip install plotly filelock
```
Expected: both install without error.

- [ ] **Step 2: Add deps to pyproject.toml**

Open `/Users/amit/Desktop/MAB_V2/pyproject.toml`. Add a `dependencies` array under `[project]`:

```toml
dependencies = [
    "pandas",
    "numpy",
    "plotly>=5.0",
    "filelock>=3.0",
]
```

- [ ] **Step 3: Create skeleton files**

Create `/Users/amit/Desktop/MAB_V2/viz/__init__.py` with:

```python
"""Compartment 3: per-step HTML diagnostic cards.

Public API:
- render_archetype_card(archetype_path) -> Path
- render_simulation_card(run_dir) -> Path
- render_rule_eval_card(rule_run_dir) -> Path
- render_variant_comparison_card(merchant, rule) -> Path

Viz reads file artifacts via shared/run_schema.py validators. It does NOT
import from archetype_lab/ or evaluation/. See CLAUDE.md and design spec §1.
"""

# Re-exports enabled after Tasks 4, 6, 8, 10 land:
# from .archetype_card import render_archetype_card
# from .simulation_card import render_simulation_card
# from .rule_eval_card import render_rule_eval_card
# from .variant_comparison_card import render_variant_comparison_card
```

Create empty `/Users/amit/Desktop/MAB_V2/viz/cli/__init__.py`, `viz/components/__init__.py`, `viz/tests/__init__.py`, and `viz/tests/fixtures/.gitkeep`.

- [ ] **Step 4: Verify**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -c "import viz; print('ok')"`
Expected: `ok`.

- [ ] **Step 5: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: scaffold viz/ skeleton; add plotly + filelock to pyproject"
```

---

### Task 2: Add `shared/run_schema.py` (run + scoring + rule-score dataclasses, TDD)

**Files:**
- Create: `shared/run_schema.py`
- Create: `shared/tests/test_run_schema.py`

**Why:** Defines the cross-compartment artifact contracts (`scoring.json`, `rule_score.json`, `meta.json`) so viz can read them safely. Each carries `schema_version="1.0"`. Validators raise `ValueError` on malformed input.

- [ ] **Step 1: Write failing tests**

Create `/Users/amit/Desktop/MAB_V2/shared/tests/test_run_schema.py` with:

```python
"""Round-trip + validator tests for shared/run_schema.py dataclasses."""
import json
from pathlib import Path

import pytest

from shared.run_schema import (
    RunMeta,
    ScoringReport,
    RuleScoreReport,
    SCORING_SCHEMA_VERSION,
    RUN_META_SCHEMA_VERSION,
    RULE_SCORE_SCHEMA_VERSION,
)


def test_run_meta_round_trip(tmp_path: Path):
    m = RunMeta(
        merchant="TMC",
        archetype="base",
        kind="baseline",
        rule=None,
        ts="2026-05-12T14-00-00Z",
        seed=42,
        max_days=15,
        archetype_path="archetypes/tmc/base.json",
        started_at="2026-05-12T14:00:00Z",
        ended_at="2026-05-12T14:00:15Z",
        n_days=15,
        status="completed",
    )
    p = tmp_path / "meta.json"
    m.to_json(p)
    b = RunMeta.from_json(p)
    assert b.merchant == "TMC"
    assert b.rule is None
    assert b.schema_version == RUN_META_SCHEMA_VERSION


def test_scoring_report_round_trip(tmp_path: Path):
    s = ScoringReport(
        overall_pass=True,
        cr_delta=0.005,
        prepaid_delta=0.001,
        control_share_delta=0.01,
        per_arm=[
            {"A1": "0", "A2": "0", "cr_delta": 0.004, "prepaid_delta": 0.0, "share_delta": 0.01, "pass": True}
        ],
        per_cell=[],
        per_cell_arm_summary={"mean_abs_cr_delta": 0.01, "within_2pp": 100, "within_5pp": 130},
        decision_parity={
            "converged_in_both": 18,
            "state_match": 16,
            "winner_match": 14,
            "per_cell": [],
        },
    )
    p = tmp_path / "scoring.json"
    s.to_json(p)
    b = ScoringReport.from_json(p)
    assert b.overall_pass is True
    assert abs(b.cr_delta - 0.005) < 1e-12
    assert b.schema_version == SCORING_SCHEMA_VERSION


def test_rule_score_report_round_trip(tmp_path: Path):
    r = RuleScoreReport(
        cells_won_vs_baseline=22,
        mean_time_to_converge=18.4,
        traffic_delta_to_winners=0.12,
        winner_correctness_vs_truth=0.85,
        per_cell=[],
    )
    p = tmp_path / "rule_score.json"
    r.to_json(p)
    b = RuleScoreReport.from_json(p)
    assert b.cells_won_vs_baseline == 22
    assert b.winner_correctness_vs_truth == 0.85
    assert b.schema_version == RULE_SCORE_SCHEMA_VERSION


def test_scoring_report_rejects_malformed_json(tmp_path: Path):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"foo": "bar"}))  # missing all required keys
    with pytest.raises(ValueError):
        ScoringReport.from_json(p)


def test_run_meta_grace_on_absent_schema_version(tmp_path: Path):
    p = tmp_path / "legacy.json"
    p.write_text(json.dumps({
        "merchant": "TMC", "archetype": "base", "kind": "baseline", "rule": None,
        "ts": "x", "seed": 1, "max_days": 1, "archetype_path": "x",
        "started_at": "x", "ended_at": "x", "n_days": 1, "status": "completed",
    }))
    b = RunMeta.from_json(p)
    assert b.schema_version == "1.0"
```

- [ ] **Step 2: Run the test — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_run_schema.py -v`
Expected: all tests FAIL (`shared.run_schema` doesn't exist).

- [ ] **Step 3: Implement `shared/run_schema.py`**

Create `/Users/amit/Desktop/MAB_V2/shared/run_schema.py` with:

```python
"""Cross-compartment artifact schemas. Each artifact carries schema_version.

- RunMeta: written to <run_dir>/meta.json
- ScoringReport: written to <run_dir>/scoring.json (baseline runs only)
- RuleScoreReport: written to <run_dir>/rule_score.json (rule-eval runs only)

Validators raise ValueError on missing required keys or wrong types.
Absent schema_version defaults to '1.0' (one-time grace; rewritten on next save).

See design spec §1 (interface contracts) and §5 (schema versioning).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional


RUN_META_SCHEMA_VERSION = "1.0"
SCORING_SCHEMA_VERSION = "1.0"
RULE_SCORE_SCHEMA_VERSION = "1.0"


def _require_keys(d: Dict, required: set, *, where: str) -> None:
    missing = required - set(d)
    if missing:
        raise ValueError(f"{where}: missing required keys {sorted(missing)}")


@dataclass
class RunMeta:
    merchant: str
    archetype: str
    kind: str                  # "baseline" or a rule name
    rule: Optional[str]
    ts: str
    seed: int
    max_days: int
    archetype_path: str
    started_at: str
    ended_at: str
    n_days: int               # actual days run (may be < max_days if completed early)
    status: str               # "completed" or "in_progress"
    schema_version: str = RUN_META_SCHEMA_VERSION

    def to_json(self, path: Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def from_json(cls, path: Path) -> "RunMeta":
        d = json.loads(Path(path).read_text())
        _require_keys(d, {
            "merchant", "archetype", "kind", "rule", "ts", "seed", "max_days",
            "archetype_path", "started_at", "ended_at", "n_days", "status",
        }, where=f"RunMeta({path})")
        d.setdefault("schema_version", "1.0")
        return cls(**d)


@dataclass
class ScoringReport:
    """Baseline-run comparison output. Written next to day_on_day.csv as scoring.json."""
    overall_pass: bool
    cr_delta: float
    prepaid_delta: float
    control_share_delta: float
    per_arm: List[Dict[str, Any]] = field(default_factory=list)
    per_cell: List[Dict[str, Any]] = field(default_factory=list)
    per_cell_arm_summary: Dict[str, Any] = field(default_factory=dict)
    decision_parity: Dict[str, Any] = field(default_factory=dict)
    schema_version: str = SCORING_SCHEMA_VERSION

    def to_json(self, path: Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2, default=str))

    @classmethod
    def from_json(cls, path: Path) -> "ScoringReport":
        d = json.loads(Path(path).read_text())
        _require_keys(d, {
            "overall_pass", "cr_delta", "prepaid_delta", "control_share_delta",
        }, where=f"ScoringReport({path})")
        d.setdefault("per_arm", [])
        d.setdefault("per_cell", [])
        d.setdefault("per_cell_arm_summary", {})
        d.setdefault("decision_parity", {})
        d.setdefault("schema_version", "1.0")
        return cls(**d)


@dataclass
class RuleScoreReport:
    """Rule-eval run output. Written next to per_cell_outcomes.csv as rule_score.json."""
    cells_won_vs_baseline: int
    mean_time_to_converge: float
    traffic_delta_to_winners: float
    winner_correctness_vs_truth: Optional[float]  # None when ground truth unknown
    per_cell: List[Dict[str, Any]] = field(default_factory=list)
    schema_version: str = RULE_SCORE_SCHEMA_VERSION

    def to_json(self, path: Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2, default=str))

    @classmethod
    def from_json(cls, path: Path) -> "RuleScoreReport":
        d = json.loads(Path(path).read_text())
        _require_keys(d, {
            "cells_won_vs_baseline", "mean_time_to_converge", "traffic_delta_to_winners",
        }, where=f"RuleScoreReport({path})")
        d.setdefault("winner_correctness_vs_truth", None)
        d.setdefault("per_cell", [])
        d.setdefault("schema_version", "1.0")
        return cls(**d)
```

- [ ] **Step 4: Run the tests — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest shared/tests/test_run_schema.py -v`
Expected: 5 tests PASS.

- [ ] **Step 5: Run full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~70 passing.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add shared/run_schema.py shared/tests/test_run_schema.py
git commit -m "feat(shared): add run_schema.py with RunMeta/ScoringReport/RuleScoreReport

Each artifact carries schema_version='1.0' with from_json grace for legacy
files. Validators raise ValueError on missing required keys."
```

---

### Task 3: Build `viz/components/` chart helpers

**Files:**
- Create: `viz/components/headline_banner.py`
- Create: `viz/components/cell_pmf_heatmap.py`
- Create: `viz/components/signal_action_grid.py`
- Create: `viz/components/decision_parity_grid.py`
- Create: `viz/components/funnel_strips.py`
- Create: `viz/tests/test_components.py`

**Why:** Card files (Tasks 4, 6, 8, 10) compose these helpers. Each helper returns either a Plotly Figure or an HTML fragment string.

- [ ] **Step 1: Write minimal tests**

Create `/Users/amit/Desktop/MAB_V2/viz/tests/test_components.py` with:

```python
"""Smoke tests for chart helpers — assert they produce non-empty HTML/figures."""
import plotly.graph_objects as go

from viz.components.headline_banner import render_banner
from viz.components.cell_pmf_heatmap import build_cell_pmf_heatmap
from viz.components.signal_action_grid import build_signal_action_grid
from viz.components.decision_parity_grid import build_decision_parity_grid
from viz.components.funnel_strips import build_funnel_strips


def test_headline_banner_emits_html_with_step_and_status():
    html = render_banner(step="ARCHETYPE FIT", subject="TMC / base", status="PASS")
    assert "ARCHETYPE FIT" in html
    assert "TMC / base" in html
    assert "PASS" in html


def test_cell_pmf_heatmap_returns_figure():
    pmf = {("L", "L", "L"): 0.1, ("L", "L", "M"): 0.2, ("L", "L", "H"): 0.7}
    fig = build_cell_pmf_heatmap(pmf, title="Cell PMF")
    assert isinstance(fig, go.Figure)


def test_signal_action_grid_returns_figure():
    cr_by_pair = {
        (("L", "L", "M"), (0, 0)): 0.20,
        (("L", "L", "M"), (1, 0)): 0.22,
    }
    fig = build_signal_action_grid(cr_by_pair, title="Signal-Action CR")
    assert isinstance(fig, go.Figure)


def test_decision_parity_grid_returns_figure():
    rows = [
        {"cell": ("L", "L", "M"), "prod_state": "treatment_winner", "sim_state": "treatment_winner",
         "prod_winner": "(1, 0)", "sim_winner": "(1, 0)", "state_match": True, "winner_match": True},
    ]
    fig = build_decision_parity_grid(rows)
    assert isinstance(fig, go.Figure)


def test_funnel_strips_returns_figure():
    fig = build_funnel_strips(
        daily_total=[100, 110, 120],
        signal_pop_rate=[0.5, 0.52, 0.51],
        eligible_rate=[0.4, 0.41, 0.40],
        empirical_daily_total=[105, 108, 122],
        empirical_signal_pop_rate=[0.51, 0.52, 0.50],
        empirical_eligible_rate=[0.40, 0.41, 0.41],
    )
    assert isinstance(fig, go.Figure)
```

- [ ] **Step 2: Run tests — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest viz/tests/test_components.py -v`
Expected: ImportError on each (modules don't exist).

- [ ] **Step 3: Implement `viz/components/headline_banner.py`**

Create with:

```python
"""Top-of-card banner. PASS / AMBER / FAIL color band + step identification."""
from html import escape

_COLOR = {"PASS": "#1e8b3e", "AMBER": "#c08400", "FAIL": "#b3261e", "INFO": "#1e5a8b"}


def render_banner(step: str, subject: str, status: str, headline: str = "") -> str:
    """Return an HTML <div> fragment for the top-of-card banner.

    step:     e.g. "ARCHETYPE FIT", "SIM RUN", "RULE EVAL"
    subject:  e.g. "TMC / base" or "TMC / base / long_tail_projection / 2026-05-12T14-00"
    status:   PASS / AMBER / FAIL / INFO
    headline: optional one-liner under the banner.
    """
    color = _COLOR.get(status, _COLOR["INFO"])
    parts = [
        f'<div style="background:{color};color:white;padding:14px 18px;border-radius:6px;margin-bottom:18px;">',
        f'<div style="font-family:system-ui;font-size:12px;letter-spacing:1px;opacity:0.85;">{escape(step)}</div>',
        f'<div style="font-family:system-ui;font-size:20px;font-weight:600;">{escape(subject)}</div>',
        f'<div style="font-family:system-ui;font-size:14px;margin-top:4px;">{escape(status)}'
        + (f' &middot; {escape(headline)}' if headline else '')
        + '</div>',
        '</div>',
    ]
    return "".join(parts)
```

- [ ] **Step 4: Implement `viz/components/cell_pmf_heatmap.py`**

Create with:

```python
"""Heatmap of the 27-cell joint PMF. Rows = S1xS2 (9 combos), Cols = S3 (3 vals)."""
from typing import Dict, Tuple

import plotly.graph_objects as go


_S_VALS = ("L", "M", "H")


def build_cell_pmf_heatmap(pmf: Dict[Tuple[str, str, str], float], *, title: str = "") -> go.Figure:
    z = []
    y_labels = []
    for s1 in _S_VALS:
        for s2 in _S_VALS:
            y_labels.append(f"S1={s1},S2={s2}")
            row = []
            for s3 in _S_VALS:
                row.append(pmf.get((s1, s2, s3), 0.0))
            z.append(row)

    fig = go.Figure(data=go.Heatmap(
        z=z, x=list(_S_VALS), y=y_labels,
        colorscale="Blues", showscale=True,
        hovertemplate="(%{y}, S3=%{x}) share=%{z:.3f}<extra></extra>",
    ))
    fig.update_layout(
        title=title,
        xaxis_title="S3",
        yaxis_title="(S1, S2)",
        height=540, width=420,
        margin=dict(l=110, r=20, t=50, b=40),
    )
    return fig
```

- [ ] **Step 5: Implement `viz/components/signal_action_grid.py`**

Create with:

```python
"""Heatmap of per-(cell, action) CR. Rows = 27 cells, Cols = 5 arms."""
from typing import Dict, Tuple, Union

import plotly.graph_objects as go

Cell = Tuple[str, str, str]
ActionToken = Union[int, str]
Action = Tuple[ActionToken, ActionToken]

_S_VALS = ("L", "M", "H")
_ARMS = ((0, 0), (0, 1), (1, 0), (1, 1), ("control", "control"))
_ARM_LABEL = {a: ("ctrl" if a == ("control", "control") else f"A1={a[0]},A2={a[1]}") for a in _ARMS}


def build_signal_action_grid(cr_by_pair: Dict[Tuple[Cell, Action], float], *, title: str = "") -> go.Figure:
    cells = [(s1, s2, s3) for s1 in _S_VALS for s2 in _S_VALS for s3 in _S_VALS]
    y_labels = [f"{c[0]},{c[1]},{c[2]}" for c in cells]
    z = []
    for cell in cells:
        row = [cr_by_pair.get((cell, arm), float("nan")) for arm in _ARMS]
        z.append(row)
    fig = go.Figure(data=go.Heatmap(
        z=z, x=[_ARM_LABEL[a] for a in _ARMS], y=y_labels,
        colorscale="Viridis", showscale=True, zauto=True,
        hovertemplate="cell=%{y}, arm=%{x}, CR=%{z:.3f}<extra></extra>",
    ))
    fig.update_layout(
        title=title,
        xaxis_title="Arm",
        yaxis_title="Cell (S1,S2,S3)",
        height=720, width=520,
        margin=dict(l=80, r=20, t=50, b=40),
    )
    return fig
```

- [ ] **Step 6: Implement `viz/components/decision_parity_grid.py`**

Create with:

```python
"""Per-cell V1 decision parity: prod vs sim outcome side by side."""
from typing import Any, Dict, List

import plotly.graph_objects as go


def build_decision_parity_grid(rows: List[Dict[str, Any]]) -> go.Figure:
    """rows is a list of dicts with keys:
        cell, prod_state, sim_state, prod_winner, sim_winner,
        state_match (bool), winner_match (bool)
    """
    labels = [f"{r['cell'][0]},{r['cell'][1]},{r['cell'][2]}" for r in rows]
    text = [
        f"prod: {r['prod_state']} -> {r['prod_winner']}<br>"
        f"sim:  {r['sim_state']} -> {r['sim_winner']}<br>"
        f"state match: {r['state_match']} | winner match: {r['winner_match']}"
        for r in rows
    ]
    colors = []
    for r in rows:
        if r["state_match"] and r["winner_match"]:
            colors.append("#1e8b3e")  # full match
        elif r["state_match"]:
            colors.append("#c08400")  # state match, winner mismatch
        else:
            colors.append("#b3261e")  # state mismatch

    fig = go.Figure(data=go.Bar(
        x=[1] * len(rows), y=labels, orientation="h",
        marker_color=colors,
        text=text, textposition="none",
        hovertemplate="%{y}<br>%{text}<extra></extra>",
    ))
    fig.update_layout(
        title="Decision parity (per cell): prod vs sim",
        xaxis=dict(showticklabels=False, range=[0, 1]),
        height=540, width=520,
        showlegend=False,
        margin=dict(l=80, r=20, t=50, b=20),
    )
    return fig
```

- [ ] **Step 7: Implement `viz/components/funnel_strips.py`**

Create with:

```python
"""Three strip plots: daily volume, daily signal-pop rate, daily eligible rate.
   Simulated series overlaid against empirical (when available)."""
from typing import Optional, Sequence

import plotly.graph_objects as go
from plotly.subplots import make_subplots


def build_funnel_strips(
    daily_total: Sequence[float],
    signal_pop_rate: Sequence[float],
    eligible_rate: Sequence[float],
    empirical_daily_total: Optional[Sequence[float]] = None,
    empirical_signal_pop_rate: Optional[Sequence[float]] = None,
    empirical_eligible_rate: Optional[Sequence[float]] = None,
) -> go.Figure:
    fig = make_subplots(rows=3, cols=1, shared_xaxes=False,
                        subplot_titles=("Daily total requests", "Signal-populated rate", "Eligible-among-populated rate"))

    def _add(row, sim, emp, name):
        x = list(range(len(sim)))
        fig.add_trace(go.Scatter(x=x, y=list(sim), name=f"{name} (sim)", mode="lines+markers"), row=row, col=1)
        if emp is not None:
            ex = list(range(len(emp)))
            fig.add_trace(go.Scatter(x=ex, y=list(emp), name=f"{name} (empirical)", mode="lines"), row=row, col=1)

    _add(1, daily_total, empirical_daily_total, "total")
    _add(2, signal_pop_rate, empirical_signal_pop_rate, "signal_pop")
    _add(3, eligible_rate, empirical_eligible_rate, "eligible")
    fig.update_layout(height=720, width=720, showlegend=True, margin=dict(l=60, r=20, t=70, b=40))
    return fig
```

- [ ] **Step 8: Run the component tests**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest viz/tests/test_components.py -v`
Expected: 5 PASS.

- [ ] **Step 9: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add viz/components/ viz/tests/test_components.py
git commit -m "feat(viz): add chart-component helpers for cards

headline_banner (HTML fragment) + cell_pmf_heatmap, signal_action_grid,
decision_parity_grid, funnel_strips (Plotly Figures). Components are pure
functions over plain-Python data; cards compose them."
```

---

### Task 4: Build `viz/archetype_card.py` (entirely new) + CLI

**Files:**
- Create: `viz/archetype_card.py`
- Create: `viz/cli/archetype_card.py`
- Create: `viz/tests/test_archetype_card.py`
- Create: `viz/tests/fixtures/sample_archetype.json` (minimal Archetype JSON)

**Why:** No equivalent exists today. Reads `archetypes/<merchant>/<name>.json`; emits `<merchant>/<name>.archetype_card.html` with fidelity headline + funnel strips + cell PMF heatmap + signal-action grid + low-historical-weight warning.

- [ ] **Step 1: Write the failing test**

Create `/Users/amit/Desktop/MAB_V2/viz/tests/test_archetype_card.py` with:

```python
"""Tests: archetype_card.html renders without exception and contains expected sections."""
from pathlib import Path

from viz.archetype_card import render_archetype_card

HERE = Path(__file__).parent


def test_renders_card_to_sibling_html_path(tmp_path: Path):
    fixture = HERE / "fixtures" / "sample_archetype.json"
    target_dir = tmp_path / "archetypes" / "demo"
    target_dir.mkdir(parents=True)
    arch_path = target_dir / "base.json"
    arch_path.write_text(fixture.read_text())

    out = render_archetype_card(arch_path)
    assert out == target_dir / "base.archetype_card.html"
    assert out.exists()


def test_card_contains_expected_sections(tmp_path: Path):
    fixture = HERE / "fixtures" / "sample_archetype.json"
    arch_path = tmp_path / "base.json"
    arch_path.write_text(fixture.read_text())

    out = render_archetype_card(arch_path)
    html = out.read_text()
    assert "ARCHETYPE FIT" in html
    assert "Cell PMF" in html or "cell pmf" in html.lower()
    assert "Signal-Action" in html or "signal-action" in html.lower() or "signal_action" in html.lower()
    # Fidelity numbers must appear
    assert "weighted" in html.lower() or "fidelity" in html.lower()
```

- [ ] **Step 2: Create the fixture**

Generate the fixture file from a real fit. Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m archetype_lab.cli.fit --merchant TMC --name base 2>&1 | tail -1
cp archetypes/tmc/base.json viz/tests/fixtures/sample_archetype.json
git add viz/tests/fixtures/sample_archetype.json
```

(The fixture is a real TMC archetype. Future tests work against it offline.)

- [ ] **Step 3: Run the test — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest viz/tests/test_archetype_card.py -v`
Expected: ImportError on `viz.archetype_card`.

- [ ] **Step 4: Implement `viz/archetype_card.py`**

Create with:

```python
"""Diagnostic card for an Archetype JSON. Written next to the JSON file.

Headline status:
- PASS  if weighted_historical_fraction >= 0.70 and low_weight_traffic_share <= 0.10
- AMBER if weighted_historical_fraction >= 0.50
- FAIL  otherwise
"""
from __future__ import annotations

from pathlib import Path

from shared.archetype_schema import Archetype
from viz.components.headline_banner import render_banner
from viz.components.cell_pmf_heatmap import build_cell_pmf_heatmap
from viz.components.signal_action_grid import build_signal_action_grid
from viz.components.funnel_strips import build_funnel_strips


def _status(fidelity: dict) -> tuple[str, str]:
    frac = fidelity["weighted_historical_fraction"]
    low_share = fidelity["low_weight_traffic_share"]
    if frac >= 0.70 and low_share <= 0.10:
        return "PASS", f"weighted historical fraction={frac:.2f}, low-weight share={low_share:.2f}"
    if frac >= 0.50:
        return "AMBER", f"weighted historical fraction={frac:.2f} (under 0.70)"
    return "FAIL", f"weighted historical fraction={frac:.2f} (under 0.50)"


def render_archetype_card(archetype_path: Path) -> Path:
    archetype_path = Path(archetype_path)
    arch = Archetype.from_json(archetype_path)
    fidelity = arch.fidelity_summary()
    status, headline = _status(fidelity)

    cr_by_pair = {k: v.cr for k, v in arch.signal_action_truth.items()}
    pmf = arch.joint_cell_pmf
    prov = arch.provenance or {}

    fig_pmf = build_cell_pmf_heatmap(pmf, title="Cell PMF (S1, S2, S3)")
    fig_sa = build_signal_action_grid(cr_by_pair, title="Signal-Action CR (135 pairs)")
    fig_funnel = build_funnel_strips(
        daily_total=prov.get("empirical_daily_total", []),
        signal_pop_rate=prov.get("empirical_daily_signal_population_rate", []),
        eligible_rate=prov.get("empirical_daily_eligible_rate", []),
    )

    subject = f"{arch.merchant_name} ({arch.merchant_id}) / {archetype_path.stem}"
    banner = render_banner(step="ARCHETYPE FIT", subject=subject, status=status, headline=headline)

    pmf_html = fig_pmf.to_html(full_html=False, include_plotlyjs="cdn")
    sa_html = fig_sa.to_html(full_html=False, include_plotlyjs=False)
    funnel_html = fig_funnel.to_html(full_html=False, include_plotlyjs=False)

    fidelity_table = (
        "<table style='font-family:system-ui;border-collapse:collapse;'>"
        + f"<tr><td><b>n_signal_action_pairs</b></td><td>{fidelity['n_signal_action_pairs']}</td></tr>"
        + f"<tr><td><b>weighted_historical_fraction</b></td><td>{fidelity['weighted_historical_fraction']:.3f}</td></tr>"
        + f"<tr><td><b>low_weight_pairs</b> (&lt;0.3)</td><td>{fidelity['low_weight_pairs']}</td></tr>"
        + f"<tr><td><b>low_weight_traffic_share</b></td><td>{fidelity['low_weight_traffic_share']:.3f}</td></tr>"
        + "</table>"
    )

    body = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>Archetype card: {arch.merchant_name} / {archetype_path.stem}</title></head>"
        f"<body style='font-family:system-ui;margin:24px;'>"
        f"{banner}"
        f"<h2>Fidelity summary</h2>{fidelity_table}"
        f"<h2>Funnel volumes (empirical)</h2>{funnel_html}"
        f"<h2>Cell PMF</h2>{pmf_html}"
        f"<h2>Signal-Action grid</h2>{sa_html}"
        f"</body></html>"
    )

    out = archetype_path.parent / f"{archetype_path.stem}.archetype_card.html"
    out.write_text(body)
    return out
```

- [ ] **Step 5: Implement `viz/cli/archetype_card.py`**

Create with:

```python
"""Idempotent CLI: render an archetype card from its JSON.

Usage:
    python -m viz.cli.archetype_card --merchant TMC --archetype base
    python -m viz.cli.archetype_card --merchant TMC --archetype variants/anti_baseline
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.paths import archetype_path as _archetype_path, variant_archetype_path as _variant_archetype_path
from viz.archetype_card import render_archetype_card


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--merchant", required=True)
    p.add_argument("--archetype", required=True,
                   help="'base' or 'variants/<name>'")
    args = p.parse_args()

    if args.archetype.startswith("variants/"):
        path = _variant_archetype_path(REPO, args.merchant, args.archetype[len("variants/"):])
    else:
        path = _archetype_path(REPO, args.merchant, args.archetype)
    if not path.exists():
        raise SystemExit(f"missing {path}")
    out = render_archetype_card(path)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 6: Run the test — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest viz/tests/test_archetype_card.py -v`
Expected: 2 PASS.

- [ ] **Step 7: Smoke-test the CLI**

Run: `cd /Users/amit/Desktop/MAB_V2 && python -m viz.cli.archetype_card --merchant TMC --archetype base`
Expected: prints `wrote archetypes/tmc/base.archetype_card.html`. Open the file in a browser to eyeball.

- [ ] **Step 8: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add viz/archetype_card.py viz/cli/archetype_card.py viz/tests/test_archetype_card.py viz/tests/fixtures/sample_archetype.json
git commit -m "feat(viz): add archetype_card with headline + PMF + SA grid + funnel strips

PASS/AMBER/FAIL based on weighted_historical_fraction + low-weight share.
Renders archetypes/<merchant>/<name>.archetype_card.html. Standalone CLI
at viz.cli.archetype_card."
```

---

### Task 5: Wire `archetype_lab/cli/fit.py` and `make_variants.py` to auto-render the archetype card

**Files:**
- Modify: `archetype_lab/cli/fit.py` (add card render at end)
- Modify: `archetype_lab/cli/make_variants.py` (add card render after each variant write)

- [ ] **Step 1: Update `fit.py`**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/fit.py`. At the top with other imports, add:

```python
from viz.archetype_card import render_archetype_card
```

At the end of `main()`, after the existing print statements, add:

```python
    card = render_archetype_card(out)
    print(f"  card written -> {card}")
```

- [ ] **Step 2: Update `make_variants.py`**

Open `/Users/amit/Desktop/MAB_V2/archetype_lab/cli/make_variants.py`. Add the same import:

```python
from viz.archetype_card import render_archetype_card
```

After the `arch.to_json(out_path)` call (or wherever each variant is written), add a card render:

```python
        card = render_archetype_card(out_path)
        print(f"  card -> {card}")
```

- [ ] **Step 3: Smoke-test**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m archetype_lab.cli.fit --merchant TMC --name base 2>&1 | tail -3
python -m archetype_lab.cli.make_variants --merchant TMC --force 2>&1 | tail -5
```
Expected: both print `card -> ...` lines pointing at `.archetype_card.html` files.

- [ ] **Step 4: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add archetype_lab/cli/fit.py archetype_lab/cli/make_variants.py
git commit -m "feat(archetype_lab): auto-render archetype card after fit / make_variants"
```

---

### Task 6: Split `scripts/compare_to_prod.py` into `evaluation/scoring.py` + `viz/simulation_card.py`

**Files:**
- Create: `evaluation/scoring.py` (math + writes `scoring.json`)
- Create: `evaluation/tests/test_scoring.py`
- Create: `viz/simulation_card.py` (renders `simulation_card.html`)
- Create: `viz/cli/simulation_card.py`
- Create: `viz/tests/test_simulation_card.py`
- Modify: `evaluation/cli/run_baseline.py` (call new scoring + viz, drop old compare import)
- Delete: `scripts/compare_to_prod.py`

**Why:** This is the load-bearing split. `evaluation/scoring.py:score_vs_prod` is the pure-math: load prod CSV + sim CSV, compute deltas, decision parity, write `scoring.json`. `viz/simulation_card.py:render_simulation_card` reads run dir + `scoring.json` + archetype JSON; renders HTML. The existing `scripts/compare_to_prod.py` already has the helpers; this task relocates them and refactors the entry function to write JSON + return a `ScoringReport`.

- [ ] **Step 1: Write the failing scoring tests**

Create `/Users/amit/Desktop/MAB_V2/evaluation/tests/test_scoring.py` with:

```python
"""Tests for evaluation.scoring.score_vs_prod.

Uses TMC's data + a fixture run dir produced beforehand. Asserts:
- scoring.json is written and is a valid ScoringReport
- per-arm, per-cell, per-cell-arm summary, decision parity sections exist
- overall_pass reflects threshold tolerances
"""
from pathlib import Path
import json

import pytest

from evaluation.scoring import score_vs_prod
from shared.run_schema import ScoringReport


@pytest.fixture(scope="module")
def tmc_baseline_run(tmp_path_factory, tmc_config):
    """Produce a tiny baseline run for TMC and yield the run dir."""
    from archetype_lab.cli.fit import main as fit_main
    from evaluation.cli.run_baseline import main as run_main
    # Pre-fit archetype (uses real merchant data). Then run a 3-day baseline.
    # Use a sys.argv trick to call the CLIs in-process.
    import sys
    sys.argv = ["fit", "--merchant", "TMC", "--name", "base"]
    fit_main()
    sys.argv = ["run", "--merchant", "TMC", "--archetype", "base", "--max-days", "3", "--seed", "42"]
    run_main()
    # Find the latest run dir under runs/tmc/base/baseline/
    base = Path(tmc_config.merchant_dir.parent.parent) / "runs" / "tmc" / "base" / "baseline"
    latest = sorted(base.iterdir(), key=lambda p: p.stat().st_mtime)[-1]
    return latest


def test_score_vs_prod_writes_scoring_json(tmc_baseline_run: Path, tmc_config):
    out = score_vs_prod(tmc_baseline_run, tmc_config)
    assert (tmc_baseline_run / "scoring.json").exists()
    assert isinstance(out, ScoringReport)


def test_scoring_report_has_required_sections(tmc_baseline_run: Path, tmc_config):
    out = score_vs_prod(tmc_baseline_run, tmc_config)
    assert out.per_arm  # at least one entry
    assert "converged_in_both" in out.decision_parity
```

- [ ] **Step 2: Run the test — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/test_scoring.py -v`
Expected: ImportError on `evaluation.scoring`.

- [ ] **Step 3: Implement `evaluation/scoring.py`**

Create `/Users/amit/Desktop/MAB_V2/evaluation/scoring.py`. The body is a refactored copy of `scripts/compare_to_prod.py`'s helpers + the `compare_run_to_prod` entry point, restructured into a single `score_vs_prod(run_dir, merchant_config) -> ScoringReport` function:

```python
"""Pure-math comparison of a sim run vs the merchant's prod day-on-day file.

score_vs_prod is the public entry: takes a run dir + a MerchantConfig,
loads both day-on-day frames, computes overall + per-arm + per-cell deltas
+ decision parity, writes <run_dir>/scoring.json, returns ScoringReport.

The math here was previously in scripts/compare_to_prod.py.
The markdown/HTML rendering moved to viz/simulation_card.py.
"""
from __future__ import annotations

from pathlib import Path

from shared.merchant_config import MerchantConfig
from shared.run_schema import ScoringReport

# The four CR/PREPAID/SHARE tolerances stay as in the legacy script.
CR_TOL = 0.02
PREPAID_TOL = 0.02
SHARE_TOL = 0.03


def score_vs_prod(run_dir: Path, cfg: MerchantConfig) -> ScoringReport:
    """Compute the comparison numbers; write scoring.json into run_dir."""
    # The implementation mirrors scripts/compare_to_prod.py:compare_run_to_prod,
    # but instead of writing markdown/CSV, it writes scoring.json via ScoringReport.
    # Steps:
    # 1) Load prod day_on_day for cfg (using cfg.experiment_csv parent +
    #    experiment_end_date — see legacy _load_prod helper).
    # 2) Load sim day_on_day from run_dir / "day_on_day.csv".
    # 3) Compute overall pass/fail using CR_TOL, PREPAID_TOL, SHARE_TOL.
    # 4) Compute per-arm rows, per-cell rows, per-(cell, arm) summary stats.
    # 5) Compute decision parity (which cells converged on both sides, state/winner matches).
    # 6) Assemble a ScoringReport, call .to_json(run_dir / "scoring.json"), return it.
    #
    # PORT GUIDANCE: copy these helpers verbatim from scripts/compare_to_prod.py
    # (renaming nothing): _parse_actions, _parse_signals, _normalize, _load_prod,
    # _load_sim, _aggregate, _share, _is_control_row, _build_overall, _build_per_arm,
    # _build_per_cell, _summarize_cell_decisions, _build_decision_parity,
    # _build_per_cell_arm_summary. Then port the body of `compare_run_to_prod`
    # below, but replace the markdown/CSV writes with a ScoringReport assembly.
    raise NotImplementedError(
        "Port the body of scripts/compare_to_prod.py:compare_run_to_prod here, "
        "replacing markdown/CSV outputs with ScoringReport.to_json. Use the "
        "module-level helpers from the same file."
    )
```

(The implementer ports the helpers + the body. The skeleton above defines the contract; the body is a mechanical refactor of existing code into the new shape. Keep the same tolerances, same delta-computation logic — only the output format changes.)

After porting, the actual `score_vs_prod` function body should be ~80–120 lines (the original `compare_run_to_prod` was ~50 lines, plus the report assembly).

- [ ] **Step 4: Run scoring tests — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/test_scoring.py -v`
Expected: 2 PASS. (If the in-process CLI fixtures error, refactor the fixture to call `score_vs_prod` against a hand-built minimal run dir instead.)

- [ ] **Step 5: Write the failing simulation_card test**

Create `/Users/amit/Desktop/MAB_V2/viz/tests/test_simulation_card.py` with:

```python
"""Tests: simulation_card.html renders + contains expected sections."""
from pathlib import Path
import json

import pytest

from viz.simulation_card import render_simulation_card


def _make_run_dir(tmp_path: Path, archetype_path: Path) -> Path:
    rd = tmp_path / "runs" / "demo" / "base" / "baseline" / "2026-01-01T00-00-00Z"
    rd.mkdir(parents=True)
    # Minimal fixtures: a meta.json, scoring.json, day_on_day.csv
    (rd / "meta.json").write_text(json.dumps({
        "merchant": "DEMO", "archetype": "base", "kind": "baseline", "rule": None,
        "ts": "2026-01-01T00-00-00Z", "seed": 42, "max_days": 3,
        "archetype_path": str(archetype_path),
        "started_at": "2026-01-01T00:00:00Z", "ended_at": "2026-01-01T00:00:05Z",
        "n_days": 3, "status": "completed", "schema_version": "1.0",
    }))
    (rd / "scoring.json").write_text(json.dumps({
        "schema_version": "1.0",
        "overall_pass": True, "cr_delta": 0.005, "prepaid_delta": 0.001,
        "control_share_delta": 0.01,
        "per_arm": [{"A1": "0", "A2": "0", "cr_delta": 0.004, "prepaid_delta": 0.0, "share_delta": 0.01, "pass": True}],
        "per_cell": [],
        "per_cell_arm_summary": {"mean_abs_cr_delta": 0.01, "within_2pp": 100, "within_5pp": 130},
        "decision_parity": {"converged_in_both": 18, "state_match": 16, "winner_match": 14, "per_cell": []},
    }))
    (rd / "day_on_day.csv").write_text("date,A1,A2,requests,orders,prepaid_orders,conversion_rate,prepaid,S1,S2,S3\n2026-01-01,0,0,1000,200,198,0.2,0.99,L,L,M\n")
    return rd


def test_renders_simulation_card(tmp_path: Path):
    fixture = Path(__file__).parent / "fixtures" / "sample_archetype.json"
    rd = _make_run_dir(tmp_path, fixture)
    out = render_simulation_card(rd)
    assert out == rd / "simulation_card.html"
    assert out.exists()


def test_card_has_headline_and_sections(tmp_path: Path):
    fixture = Path(__file__).parent / "fixtures" / "sample_archetype.json"
    rd = _make_run_dir(tmp_path, fixture)
    out = render_simulation_card(rd)
    html = out.read_text()
    assert "SIM RUN" in html
    assert "Decision parity" in html or "decision parity" in html.lower()
    assert "per-arm" in html.lower() or "per arm" in html.lower()
```

- [ ] **Step 6: Implement `viz/simulation_card.py`**

Create with the contract:

```python
"""Diagnostic card for a baseline sim run.

Reads:
  <run_dir>/meta.json
  <run_dir>/scoring.json
  archetypes/<merchant>/<archetype>.json (via meta.archetype_path)

Writes:
  <run_dir>/simulation_card.html

Headline:
  PASS  if scoring.overall_pass else FAIL.
"""
from __future__ import annotations

from pathlib import Path

from shared.archetype_schema import Archetype
from shared.run_schema import RunMeta, ScoringReport
from viz.components.headline_banner import render_banner
from viz.components.decision_parity_grid import build_decision_parity_grid


def render_simulation_card(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    meta = RunMeta.from_json(run_dir / "meta.json")
    scoring = ScoringReport.from_json(run_dir / "scoring.json")

    # Resolve archetype path: meta.archetype_path is repo-relative (or absolute).
    arch_path = Path(meta.archetype_path)
    if not arch_path.is_absolute():
        # Walk up from run_dir to repo root: runs/<m>/<arch>/<kind>/<ts>/  -> 5 parents up.
        arch_path = run_dir.parents[4] / arch_path
    arch = Archetype.from_json(arch_path) if arch_path.exists() else None

    status = "PASS" if scoring.overall_pass else "FAIL"
    headline = (
        f"CR Δ={scoring.cr_delta:+.3f}, Prepaid Δ={scoring.prepaid_delta:+.3f}, "
        f"converged in both={scoring.decision_parity.get('converged_in_both', 0)}/27"
    )
    subject = f"{meta.merchant} / {meta.archetype} / baseline / {meta.ts}"
    banner = render_banner(step="SIM RUN", subject=subject, status=status, headline=headline)

    # Decision-parity grid: feed it the per-cell rows from scoring.json
    parity_rows = scoring.decision_parity.get("per_cell", [])
    parity_html = ""
    if parity_rows:
        fig = build_decision_parity_grid(parity_rows)
        parity_html = fig.to_html(full_html=False, include_plotlyjs="cdn")

    # Per-arm table (HTML <table> over scoring.per_arm)
    per_arm_html = _render_per_arm_table(scoring.per_arm)

    # Per-cell-arm summary (key numbers)
    summary = scoring.per_cell_arm_summary
    summary_html = (
        "<table style='font-family:system-ui;border-collapse:collapse;'>"
        + "".join(f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in summary.items())
        + "</table>"
    )

    body = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>Sim run card: {meta.merchant} / {meta.archetype}</title></head>"
        f"<body style='font-family:system-ui;margin:24px;'>"
        f"{banner}"
        f"<h2>Per-arm deltas</h2>{per_arm_html}"
        f"<h2>Per-(cell, arm) summary</h2>{summary_html}"
        f"<h2>Decision parity</h2>{parity_html}"
        f"</body></html>"
    )

    out = run_dir / "simulation_card.html"
    out.write_text(body)
    return out


def _render_per_arm_table(rows: list[dict]) -> str:
    if not rows:
        return "<p><i>no per-arm data</i></p>"
    headers = ["A1", "A2", "cr_delta", "prepaid_delta", "share_delta", "pass"]
    th = "".join(f"<th>{h}</th>" for h in headers)
    tr = "".join(
        "<tr>" + "".join(f"<td>{r.get(h, '')}</td>" for h in headers) + "</tr>"
        for r in rows
    )
    return f"<table style='font-family:system-ui;border-collapse:collapse;'><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"
```

- [ ] **Step 7: Implement `viz/cli/simulation_card.py`**

```python
"""Idempotent CLI: render a simulation card for a run dir.

Usage:
    python -m viz.cli.simulation_card --run-dir runs/tmc/base/baseline/<ts>
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from viz.simulation_card import render_simulation_card


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir", required=True, type=Path)
    args = p.parse_args()
    out = render_simulation_card(args.run_dir)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 8: Run the simulation_card tests — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest viz/tests/test_simulation_card.py -v`
Expected: 2 PASS.

- [ ] **Step 9: Wire `evaluation/cli/run_baseline.py` to write meta.json + call new scoring + viz**

Open `/Users/amit/Desktop/MAB_V2/evaluation/cli/run_baseline.py`. Make these changes:

1. Replace `from scripts.compare_to_prod import compare_run_to_prod` with:
```python
from evaluation.scoring import score_vs_prod
from viz.simulation_card import render_simulation_card
from shared.run_schema import RunMeta
```

2. After the run dir is populated with day_on_day.csv etc., write `meta.json` using `RunMeta`:
```python
meta = RunMeta(
    merchant=args.merchant,
    archetype=args.archetype,
    kind="baseline",
    rule=None,
    ts=ts,
    seed=args.seed,
    max_days=args.max_days,
    archetype_path=str(archetype_path.relative_to(REPO)),
    started_at=started_at,
    ended_at=ended_at,
    n_days=result["days_run"],
    status=result["status"],
)
meta.to_json(run_dir / "meta.json")
```

3. Replace the old `compare_run_to_prod(...)` block (around line 233) with:
```python
if not args.no_compare:
    report = score_vs_prod(run_dir, cfg)
    card = render_simulation_card(run_dir)
    print(f"  scoring: overall_pass={report.overall_pass}, CR Δ={report.cr_delta:+.3f}")
    print(f"  card -> {card}")
```

4. The old code printed per-arm summaries etc. — those can be dropped since the card now carries them. (Keep the run dir path print.)

- [ ] **Step 10: Delete `scripts/compare_to_prod.py`**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git rm scripts/compare_to_prod.py
```

- [ ] **Step 11: Smoke-test end-to-end**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m evaluation.cli.run_baseline --merchant TMC --archetype base --max-days 3 --seed 42 2>&1 | tail -10
```
Expected: completes; creates `runs/tmc/base/baseline/<ts>/{day_on_day,daily_summary,final_grid}.csv, meta.json, scoring.json, simulation_card.html, mab_optimizer.log`.

Open the HTML in a browser and verify the banner shows the merchant + archetype + status + headline; per-arm table renders; decision-parity grid renders.

- [ ] **Step 12: Run full test suite**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~75 passing.

- [ ] **Step 13: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: split compare_to_prod into evaluation.scoring + viz.simulation_card

scripts/compare_to_prod.py is deleted. Scoring math (write scoring.json)
lives in evaluation.scoring; rendering (write simulation_card.html) lives
in viz.simulation_card. run_baseline.py writes meta.json then calls both.
comparison_to_prod.csv/.md is no longer produced; simulation_card.html
supersedes them for new runs."
```

---

### Task 7: Split `scripts/compare_rule_to_baseline.py` into `evaluation/scoring.py` (extend) + `viz/rule_eval_card.py`

**Files:**
- Modify: `evaluation/scoring.py` (add `score_vs_baseline` + `score_vs_truth`)
- Create: `viz/rule_eval_card.py`
- Create: `viz/cli/rule_eval_card.py`
- Create: `viz/tests/test_rule_eval_card.py`
- Modify: `evaluation/tests/test_scoring.py` (extend with new function tests)
- Delete: `scripts/compare_rule_to_baseline.py`

**Why:** Same shape as Task 6 but for rule-eval runs. `score_vs_baseline(rule_run, baseline_run) -> RuleScoreReport` computes cells-won, time-to-converge, traffic delta. `score_vs_truth(rule_run, variant_archetype) -> float` computes winner-correctness vs ground truth (only when archetype is a variant). Both write `rule_score.json` inside the rule run dir.

- [ ] **Step 1: Add tests for the new scoring functions**

Open `/Users/amit/Desktop/MAB_V2/evaluation/tests/test_scoring.py` and append:

```python
from evaluation.scoring import score_vs_baseline, score_vs_truth
from shared.run_schema import RuleScoreReport
from shared.archetype_schema import Archetype


def test_score_vs_baseline_writes_rule_score_json(tmp_path: Path):
    # Hand-build a minimal baseline + rule run.
    # (Engineer: populate two run dirs with day_on_day.csv and per_cell_outcomes.csv
    # using minimal fixtures, then call score_vs_baseline.)
    pytest.skip("Implement after porting the helpers from compare_rule_to_baseline.py")


def test_score_vs_truth_returns_correctness_fraction(tmp_path: Path):
    pytest.skip("Implement after porting the helpers from compare_rule_to_baseline.py")
```

(The skips are intentional placeholders; the engineer un-skips and fills in once the math is ported. See Step 3.)

- [ ] **Step 2: Run tests — confirm they skip (not fail)**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/test_scoring.py -v`
Expected: 2 pass + 2 skipped.

- [ ] **Step 3: Extend `evaluation/scoring.py`**

Append two new functions to `evaluation/scoring.py`:

```python
def score_vs_baseline(rule_run_dir: Path, baseline_run_dir: Path) -> RuleScoreReport:
    """Compute rule-vs-baseline metrics; write rule_score.json into rule_run_dir.

    PORT GUIDANCE: helpers + main logic come from
    scripts/compare_rule_to_baseline.py. Specifically:
      - count cells where the rule "won" (converged faster, or to a better arm)
      - compute mean time-to-converge across all 27 cells (None if no convergence)
      - compute traffic-delta-to-winners vs baseline's final state
      - assemble per-cell rows for the card
    Returns RuleScoreReport (also writes rule_run_dir / 'rule_score.json').
    """
    raise NotImplementedError("Port the body from scripts/compare_rule_to_baseline.py")


def score_vs_truth(rule_run_dir: Path, variant_archetype: Archetype) -> float:
    """Return fraction of cells where the rule's final winner matches the variant's
    known true winner (provenance.variant_winner_per_cell).

    For non-variant archetypes (no ground truth), callers should not call this.
    """
    raise NotImplementedError("Port the winner-match logic from compare_rule_to_baseline.py")
```

After the engineer ports the body, un-skip the tests in Step 1.

- [ ] **Step 4: Write the failing rule_eval_card test**

Create `/Users/amit/Desktop/MAB_V2/viz/tests/test_rule_eval_card.py` mirroring `test_simulation_card.py` but with rule_score.json fixtures. Same structure: build a fake rule run dir under `tmp_path`, populate meta.json + rule_score.json + per_cell_outcomes.csv, call `render_rule_eval_card`, assert HTML exists and contains "RULE EVAL" + per-cell convergence section + winner-correctness mention.

(Detailed fixture body parallels test_simulation_card.py — adapt with rule-specific fields.)

- [ ] **Step 5: Implement `viz/rule_eval_card.py`**

Same shape as `simulation_card.py`:
- Read `meta.json` (`RunMeta`).
- Read `rule_score.json` (`RuleScoreReport`).
- Optionally read the archetype JSON; if it's a variant (provenance.fitted_from_history is False), display the winner-correctness section.
- Banner: `step="RULE EVAL"`, status PASS if `cells_won_vs_baseline > 0` and (when truth exists) `winner_correctness_vs_truth >= 0.7`, else AMBER, else FAIL.
- Body sections: per-cell convergence-day chart, per-cell winner-vs-truth table (when applicable), traffic delta summary.

The implementer can adapt the existing presentation logic from `scripts/compare_rule_to_baseline.py` (look at how it currently formats its summary printouts).

- [ ] **Step 6: Implement `viz/cli/rule_eval_card.py`**

Mirror `viz/cli/simulation_card.py`.

- [ ] **Step 7: Wire `evaluation/cli/run_rule.py` to write meta.json + call new scoring + viz**

Open `/Users/amit/Desktop/MAB_V2/evaluation/cli/run_rule.py`. Add:

```python
from evaluation.scoring import score_vs_baseline, score_vs_truth
from viz.rule_eval_card import render_rule_eval_card
from shared.run_schema import RunMeta
```

After the run dir is populated:
```python
meta = RunMeta(
    merchant=args.merchant, archetype=args.archetype, kind=args.rule, rule=args.rule,
    ts=ts, seed=args.seed, max_days=args.max_days,
    archetype_path=str(arch_path.relative_to(REPO)),
    started_at=started_at, ended_at=ended_at,
    n_days=result["days_run"], status=result["status"],
)
meta.to_json(run_dir / "meta.json")
```

Then find a matching baseline run for comparison (most-recent baseline under `runs/<merchant>/<archetype>/baseline/`; skip if none exists, just log a note):
```python
baseline_root = REPO / "runs" / args.merchant.lower() / args.archetype / "baseline"
baseline_runs = sorted(baseline_root.glob("*"), key=lambda p: p.stat().st_mtime) if baseline_root.exists() else []
if baseline_runs:
    report = score_vs_baseline(run_dir, baseline_runs[-1])
else:
    report = score_vs_baseline(run_dir, run_dir)  # degenerate: no baseline available
```

If the archetype is a variant:
```python
arch = Archetype.from_json(arch_path)
if (arch.provenance or {}).get("fitted_from_history") is False:
    correctness = score_vs_truth(run_dir, arch)
    # also stamp it into rule_score.json by re-reading + saving
```

Then:
```python
card = render_rule_eval_card(run_dir)
print(f"  card -> {card}")
```

- [ ] **Step 8: Delete `scripts/compare_rule_to_baseline.py`**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git rm scripts/compare_rule_to_baseline.py
```

- [ ] **Step 9: Smoke-test**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
python -m evaluation.cli.run_rule --merchant TMC --archetype variants/baseline_projected --rule long_tail_projection --max-days 3 --seed 42 2>&1 | tail -10
```
Expected: completes; produces `rule_score.json` + `rule_eval_card.html` in the run dir. Eyeball the card.

- [ ] **Step 10: Full test suite + commit**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: all passing.

```bash
git add -A
git commit -m "refactor: split compare_rule_to_baseline into evaluation.scoring + viz.rule_eval_card

evaluation.scoring.score_vs_baseline and score_vs_truth write rule_score.json.
viz.rule_eval_card renders rule_eval_card.html. run_rule.py wires both up.
scripts/compare_rule_to_baseline.py deleted."
```

---

### Task 8: Replace `scripts/rule_performance.py` and `scripts/variant_comparison.py` with cross-variant card

**Files:**
- Create: `viz/variant_comparison_card.py`
- Create: `viz/cli/variant_comparison_card.py`
- Create: `viz/tests/test_variant_comparison_card.py`
- Modify: `evaluation/scoring.py` (add cross-variant aggregate helper if needed)
- Delete: `scripts/rule_performance.py`, `scripts/variant_comparison.py`

**Why:** The two remaining script files both produce cross-variant summaries. Combine them into one card that's reads `runs/index.csv` (added in Task 10) + the per-variant `rule_score.json` files. Output: `runs/<merchant>/variant_comparison_<rule>_<ts>.html`.

- [ ] **Step 1: Implement `viz/variant_comparison_card.py`**

Reads `runs/index.csv` filtered to `merchant=<m>, rule=<r>`. For each matching row, reads its `rule_score.json`. Builds a comparison table (variant × key metric: cells_won, mean_ttc, winner_correctness, traffic_delta). Renders an HTML card.

Output file: `runs/<merchant_lower>/variant_comparison_<rule>_<ts>.html`.

- [ ] **Step 2: Implement `viz/cli/variant_comparison_card.py`**

```python
"""Cross-variant comparison card for one rule.

Usage:
    python -m viz.cli.variant_comparison_card --merchant TMC --rule long_tail_projection
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from viz.variant_comparison_card import render_variant_comparison_card


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--merchant", required=True)
    p.add_argument("--rule", required=True)
    args = p.parse_args()
    out = render_variant_comparison_card(REPO, args.merchant, args.rule)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Add minimal test**

Create `/Users/amit/Desktop/MAB_V2/viz/tests/test_variant_comparison_card.py`. Build a tiny `runs/index.csv` + a couple of `rule_score.json` fixtures under `tmp_path`, call `render_variant_comparison_card`, assert HTML output exists and contains the expected variant names.

- [ ] **Step 4: Delete the obsolete scripts**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git rm scripts/rule_performance.py scripts/variant_comparison.py
```

- [ ] **Step 5: Smoke-test**

(Requires `runs/index.csv` from Task 10; do this step after Task 10 lands.)

Run: `cd /Users/amit/Desktop/MAB_V2 && python -m viz.cli.variant_comparison_card --merchant TMC --rule long_tail_projection 2>&1 | tail -3`
Expected: prints `wrote runs/tmc/variant_comparison_long_tail_projection_<ts>.html`.

- [ ] **Step 6: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "feat(viz): variant_comparison_card replaces scripts/rule_performance + variant_comparison

Single cross-variant card per (merchant, rule). Reads runs/index.csv.
Two legacy scripts deleted."
```

---

### Task 9: Activate `runs/index.csv` — appender + the standalone scoring/rebuild CLIs

**Files:**
- Create: `evaluation/run_index.py` (the appender)
- Create: `evaluation/cli/rebuild_index.py`
- Create: `evaluation/cli/score.py`
- Create: `evaluation/tests/test_run_index.py`
- Modify: `evaluation/cli/run_baseline.py` (call `append_index_row`)
- Modify: `evaluation/cli/run_rule.py` (call `append_index_row`)

- [ ] **Step 1: Write failing tests**

Create `/Users/amit/Desktop/MAB_V2/evaluation/tests/test_run_index.py`:

```python
"""Tests for the runs/index.csv appender."""
from pathlib import Path
import pandas as pd
import pytest

from evaluation.run_index import append_index_row, INDEX_HEADER


def test_first_append_writes_header(tmp_path: Path):
    idx = tmp_path / "runs" / "index.csv"
    append_index_row(idx, {
        "run_id": "20260512T140003_a91", "kind": "baseline", "merchant": "TMC",
        "archetype": "base", "rule": "", "ts": "2026-05-12T14-00-03Z", "seed": 42,
        "n_days": 15, "status": "completed", "cells_converged": 18,
        "fidelity_pass": "PASS", "headline": "ok",
    })
    assert idx.exists()
    df = pd.read_csv(idx)
    assert list(df.columns) == INDEX_HEADER
    assert len(df) == 1


def test_second_append_does_not_duplicate_header(tmp_path: Path):
    idx = tmp_path / "runs" / "index.csv"
    row_a = {k: "" for k in INDEX_HEADER}
    row_a["run_id"] = "a"
    row_b = dict(row_a, run_id="b")
    append_index_row(idx, row_a)
    append_index_row(idx, row_b)
    df = pd.read_csv(idx)
    assert len(df) == 2
    assert sorted(df["run_id"].tolist()) == ["a", "b"]


def test_concurrent_appends_serialize(tmp_path: Path):
    """File lock prevents row interleaving on concurrent writes."""
    import threading
    idx = tmp_path / "runs" / "index.csv"
    def go(n):
        row = {k: "" for k in INDEX_HEADER}
        row["run_id"] = str(n)
        append_index_row(idx, row)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(20)]
    for t in threads: t.start()
    for t in threads: t.join()
    df = pd.read_csv(idx)
    assert len(df) == 20
    assert sorted(df["run_id"].astype(str).tolist()) == sorted(str(i) for i in range(20))
```

- [ ] **Step 2: Run — expect failure**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/test_run_index.py -v`
Expected: ImportError on `evaluation.run_index`.

- [ ] **Step 3: Implement `evaluation/run_index.py`**

```python
"""Appender for runs/index.csv. Concurrent-safe via filelock.

Schema is fixed by INDEX_HEADER. Writers pass a dict; missing keys are written
as empty strings. The header is written automatically on the first append.
"""
from __future__ import annotations

import csv
from pathlib import Path

from filelock import FileLock


INDEX_HEADER = [
    "run_id", "kind", "merchant", "archetype", "rule", "ts", "seed",
    "n_days", "status", "cells_converged", "fidelity_pass", "headline",
]


def append_index_row(index_path: Path, row: dict) -> None:
    index_path = Path(index_path)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(index_path) + ".lock")
    with lock:
        exists = index_path.exists()
        with index_path.open("a", newline="") as f:
            w = csv.writer(f)
            if not exists:
                w.writerow(INDEX_HEADER)
            w.writerow([row.get(k, "") for k in INDEX_HEADER])
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest evaluation/tests/test_run_index.py -v`
Expected: 3 PASS.

- [ ] **Step 5: Wire into both run CLIs**

In both `evaluation/cli/run_baseline.py` and `evaluation/cli/run_rule.py`, after the card is rendered, append a row:

```python
from evaluation.run_index import append_index_row
from shared.paths import runs_index_path

run_id = f"{ts}_{experiment_id[:3]}"
append_index_row(runs_index_path(REPO), {
    "run_id": run_id,
    "kind": "baseline",  # or args.rule for run_rule
    "merchant": args.merchant,
    "archetype": args.archetype,
    "rule": "" if "baseline" else args.rule,  # set appropriately
    "ts": ts, "seed": args.seed, "n_days": result["days_run"],
    "status": result["status"],
    "cells_converged": result.get("cells_converged", ""),
    "fidelity_pass": "PASS" if (args.no_compare or report.overall_pass) else "FAIL",
    "headline": "",
})
```

(Adapt the kind/rule fields as appropriate for each CLI.)

- [ ] **Step 6: Implement `evaluation/cli/score.py` (idempotent rescore)**

```python
"""Idempotent re-score: recompute scoring.json (or rule_score.json) for an
existing run dir. Useful when the scoring math changes.

Usage:
    python -m evaluation.cli.score --run-dir runs/tmc/base/baseline/<ts>
"""
import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config
from shared.run_schema import RunMeta


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-dir", required=True, type=Path)
    args = p.parse_args()
    meta = RunMeta.from_json(args.run_dir / "meta.json")
    cfg = load_merchant_config(meta.merchant, REPO)
    if meta.kind == "baseline":
        from evaluation.scoring import score_vs_prod
        from viz.simulation_card import render_simulation_card
        score_vs_prod(args.run_dir, cfg)
        card = render_simulation_card(args.run_dir)
    else:
        from evaluation.scoring import score_vs_baseline
        from viz.rule_eval_card import render_rule_eval_card
        # Find the most-recent matching baseline:
        baseline_root = REPO / "runs" / meta.merchant.lower() / meta.archetype / "baseline"
        baseline_runs = sorted(baseline_root.glob("*"), key=lambda x: x.stat().st_mtime) if baseline_root.exists() else []
        if not baseline_runs:
            raise SystemExit("no baseline run found to score against")
        score_vs_baseline(args.run_dir, baseline_runs[-1])
        card = render_rule_eval_card(args.run_dir)
    print(f"rescored. card -> {card}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 7: Implement `evaluation/cli/rebuild_index.py`**

```python
"""One-time: walk runs/ and reconstruct runs/index.csv from meta.json files.

Usage:
    python -m evaluation.cli.rebuild_index
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from shared.paths import runs_index_path
from shared.run_schema import RunMeta
from evaluation.run_index import append_index_row, INDEX_HEADER


def main() -> None:
    runs_root = REPO / "runs"
    idx = runs_index_path(REPO)
    if idx.exists():
        idx.unlink()
    count = 0
    for meta_path in runs_root.rglob("meta.json"):
        try:
            m = RunMeta.from_json(meta_path)
        except Exception as e:
            print(f"skip {meta_path}: {e}")
            continue
        row = {
            "run_id": meta_path.parent.name,
            "kind": m.kind, "merchant": m.merchant, "archetype": m.archetype,
            "rule": m.rule or "", "ts": m.ts, "seed": m.seed,
            "n_days": m.n_days, "status": m.status, "cells_converged": "",
            "fidelity_pass": "", "headline": "",
        }
        append_index_row(idx, row)
        count += 1
    print(f"rebuilt {idx} with {count} rows")


if __name__ == "__main__":
    main()
```

- [ ] **Step 8: Smoke-test the index machinery**

```bash
cd /Users/amit/Desktop/MAB_V2
rm -f runs/index.csv runs/index.csv.lock
python -m evaluation.cli.run_baseline --merchant TMC --archetype base --max-days 3 --seed 42 2>&1 | tail -3
python -m evaluation.cli.run_rule --merchant TMC --archetype base --rule long_tail_projection --max-days 3 --seed 42 2>&1 | tail -3
cat runs/index.csv
```

Expected: `runs/index.csv` exists with header + 2 rows. Test `rebuild_index`:
```bash
python -m evaluation.cli.rebuild_index 2>&1 | tail -3
```
Expected: prints `rebuilt ... with N rows` where N matches the number of `meta.json` files under `runs/`.

- [ ] **Step 9: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "feat(evaluation): runs/index.csv appender + score/rebuild_index CLIs

filelock-protected appender. run_baseline + run_rule append on each run.
evaluation.cli.score rescores an existing run dir idempotently.
evaluation.cli.rebuild_index walks runs/ to reconstruct the index."
```

---

### Task 10: Delete `scripts/` entirely + add top-level smoke test + final CLAUDE.md sweep

**Files:**
- Delete: `scripts/` (whole directory, if anything still there)
- Create: `tests/test_smoke.py`
- Modify: `CLAUDE.md` (exhaustive update)

- [ ] **Step 1: Verify `scripts/` is empty**

Run: `ls /Users/amit/Desktop/MAB_V2/scripts/`
Expected: only `__init__.py`. If anything else, audit before deleting.

- [ ] **Step 2: Delete `scripts/`**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
git rm -r scripts/
```

- [ ] **Step 3: Verify nothing imports from scripts/**

Run:
```bash
cd /Users/amit/Desktop/MAB_V2
grep -rn "^from scripts\.\|^import scripts" --include="*.py" . 2>&1 | grep -v __pycache__ || echo "clean"
```
Expected: `clean`.

- [ ] **Step 4: Create the smoke test**

Create `/Users/amit/Desktop/MAB_V2/tests/test_smoke.py`:

```python
"""End-to-end smoke: fit -> run baseline -> render simulation card.

Slow (~20s). Marked @pytest.mark.smoke; excluded from default test runs.
Run with: pytest -m smoke
"""
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke


def test_end_to_end_fit_run_card(tmc_config, tmp_path: Path, monkeypatch):
    """The happy path: fit, run V1 baseline, score, render card. All without
    intermediate manual steps. Asserts the final card exists and is non-empty."""
    REPO = tmc_config.merchant_dir.parent.parent
    import sys

    # 1) fit
    from archetype_lab.cli.fit import main as fit_main
    sys.argv = ["fit", "--merchant", "TMC", "--name", "base"]
    fit_main()

    # 2) run baseline (3 days; minimal)
    from evaluation.cli.run_baseline import main as run_main
    sys.argv = ["run", "--merchant", "TMC", "--archetype", "base", "--max-days", "3", "--seed", "42"]
    run_main()

    # 3) Find the latest run dir and assert the card is there
    base = REPO / "runs" / "tmc" / "base" / "baseline"
    latest = sorted(base.iterdir(), key=lambda p: p.stat().st_mtime)[-1]
    assert (latest / "simulation_card.html").exists()
    html = (latest / "simulation_card.html").read_text()
    assert "SIM RUN" in html

    # 4) Verify index.csv was appended
    idx = REPO / "runs" / "index.csv"
    assert idx.exists()
    assert "TMC" in idx.read_text()
```

- [ ] **Step 5: Run the smoke test**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -m smoke -v`
Expected: 1 test PASS (or skip + reason if data CSVs aren't present; investigate any skip).

- [ ] **Step 6: Run the full test suite to verify no regressions**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~75–80 passing. Smoke test runs by default too unless filtered.

- [ ] **Step 7: Sweep CLAUDE.md**

Open `/Users/amit/Desktop/MAB_V2/CLAUDE.md`. Required changes:

1. Update the directory map to reflect the final state — remove `scripts/`, `simulator/`; ensure all four compartments + `tests/` are shown.
2. Update every recipe section to use `python -m <compartment>.cli.<cmd>` invocations exclusively. No `python scripts/...` invocations should remain.
3. Add a new "Diagnostic cards" subsection under Module reference describing the three cards + the variant_comparison_card, with file paths and what each shows.
4. Update the auto-comparison section to reference `evaluation/scoring.py` + `viz/simulation_card.py` (not the deleted `compare_to_prod.py`).
5. Update the "Decision-parity comparison" section if anything about the table source has changed.
6. Update the file paths in the variant-design section to reflect the new layout.
7. Add a top-of-file "How outputs are organized" subsection: archetypes/<m>/<n>.json, runs/<m>/<archetype>/<kind>/<ts>/, runs/index.csv, the three card filenames.

Run a final grep to be sure:
```bash
grep -n "scripts/\|simulator\." CLAUDE.md
```
Expected: no matches (other than possibly historical notes — fix any that look like live instructions).

- [ ] **Step 8: Clean up the stray `mab_optimizer.log` at repo root**

```bash
cd /Users/amit/Desktop/MAB_V2
rm -f mab_optimizer.log
```

- [ ] **Step 9: Commit**

```bash
cd /Users/amit/Desktop/MAB_V2
git add -A
git commit -m "refactor: delete scripts/ + add smoke test + final CLAUDE.md sweep

Repo is fully compartmentalized. Smoke test exercises fit -> run -> card
end to end. CLAUDE.md updated to reflect final dir map + new recipes
(all CLI invocations are python -m <compartment>.cli.<cmd>)."
```

---

### Task 11: Phase 4 verification gate

- [ ] **Step 1: Full test suite green (incl. smoke)**

Run: `cd /Users/amit/Desktop/MAB_V2 && pytest -q`
Expected: ~75–80 tests PASS, 0 failing, 0 errored.

- [ ] **Step 2: Each card opens as renderable HTML**

```bash
cd /Users/amit/Desktop/MAB_V2
ls archetypes/tmc/base.archetype_card.html
ls archetypes/tmc/variants/*.archetype_card.html
# Latest baseline + rule run dirs:
ls runs/tmc/base/baseline/*/simulation_card.html
ls runs/tmc/base/*/rule_eval_card.html 2>&1 || echo "no rule runs yet"
```

For each, open in a browser; verify:
- The banner identifies the step + merchant + archetype unambiguously.
- The status (PASS/AMBER/FAIL) is set correctly.
- The expected sections are present (per the card's spec).

- [ ] **Step 3: `runs/index.csv` populated**

Run: `cd /Users/amit/Desktop/MAB_V2 && head -5 runs/index.csv && echo "---" && wc -l runs/index.csv`
Expected: header + at least one row per recent run; total line count > 1.

- [ ] **Step 4: Directory tree matches spec §1**

```bash
cd /Users/amit/Desktop/MAB_V2
ls -d shared/ archetype_lab/ evaluation/ viz/ data/ archetypes/ runs/ docs/ tests/
test ! -d simulator && test ! -d scripts && echo "simulator/ and scripts/ are gone"
```

Expected: top-level dirs match the spec; no `simulator/` or `scripts/`.

- [ ] **Step 5: Open the Phase 4 PR**

Title: `refactor: phase 4 — stand up viz/, split scoring, index, smoke; delete scripts/`

Body: summarize the new card pipeline, the scoring split, `runs/index.csv`, the smoke test, and the deleted `scripts/`. Reference the spec.

Merge to complete the refactor.

---

## Phase 4 self-review checklist

- [ ] `viz/` contains `__init__.py`, `archetype_card.py`, `simulation_card.py`, `rule_eval_card.py`, `variant_comparison_card.py`, `components/`, `cli/`, `tests/`.
- [ ] `evaluation/` gained `scoring.py`, `run_index.py`, `cli/score.py`, `cli/rebuild_index.py`.
- [ ] `shared/` gained `run_schema.py`.
- [ ] `scripts/` is deleted.
- [ ] `simulator/` is still deleted.
- [ ] No imports of `scripts.*` or `simulator.*` exist anywhere.
- [ ] Each card command is idempotent and produces valid HTML against a fixture run dir.
- [ ] `runs/index.csv` exists; rows appended per new run; rebuild command works.
- [ ] `pytest -q`: ~75+ passing. `pytest -m smoke`: 1 PASS.
- [ ] CLAUDE.md fully reflects the final state — no `scripts/` invocations.

---

## After all four phases

- The repo is fully compartmentalized per `docs/superpowers/specs/2026-05-12-mab-v2-compartmentalization-design.md`.
- All future V2 rule work happens against `evaluation/rules/`; results are surfaced via `rule_eval_card.html` + `variant_comparison_card.html`.
- Future "explode the experimentation space" work builds on `runs/index.csv` — e.g., a static-site browser that indexes all cards. That's a fresh design + plan, not part of this refactor.
