"""Smoke tests for viz/_chart_utils.py — each helper returns a non-empty artifact."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from viz._chart_utils import (
    bar_with_baseline,
    decision_parity_table,
    figure_to_html_chunk,
    headline_block,
    heatmap_27cells,
    scatter_tradeoff,
    wrap_html,
)


def test_bar_with_baseline_returns_figure():
    fig = bar_with_baseline(
        values=[1.2, 2.3, -0.5],
        labels=["hard_stop", "traffic_convergence", "long_tail_projection"],
        baseline_value=0.0,
        title="ΔCR (pp) vs baseline",
    )
    assert isinstance(fig, go.Figure)
    assert fig.data, "expected at least one trace"


def test_scatter_tradeoff_returns_figure():
    fig = scatter_tradeoff(
        x=[15, 22, 31],
        y=[-0.2, 0.4, 1.1],
        labels=["A", "B", "C"],
        x_label="days_to_convergence",
        y_label="ΔCR (pp)",
        color=[0.0, -0.1, 0.2],
        color_label="ΔPrepaid (pp)",
    )
    assert isinstance(fig, go.Figure)
    assert fig.data


def test_heatmap_27cells_handles_partial_data():
    values = {
        ("L", "L", "L"): 0.1,
        ("H", "H", "H"): -0.4,
        ("M", "M", "M"): 0.0,
    }
    fig = heatmap_27cells(values, title="parity per cell")
    assert isinstance(fig, go.Figure)
    # 3 rows × 9 cols
    z = fig.data[0].z
    assert len(z) == 3
    assert all(len(row) == 9 for row in z)


def test_decision_parity_table_renders_html():
    df = pd.DataFrame([
        {"S1": "L", "S2": "L", "S3": "L",
         "baseline_converged_day": 12, "rule_converged_day": 9,
         "baseline_state": "treatment_winner", "rule_state": "treatment_winner",
         "baseline_winner": "1,1", "rule_winner": "1,1",
         "ground_truth": "1,1", "rule_vs_baseline": "match"},
        {"S1": "H", "S2": "H", "S3": "H",
         "baseline_converged_day": None, "rule_converged_day": 30,
         "baseline_state": "in_progress", "rule_state": "control_only",
         "baseline_winner": "(none)", "rule_winner": "control,control",
         "ground_truth": "0,1", "rule_vs_baseline": "rule_decided_baseline_did_not"},
    ])
    html = decision_parity_table(df)
    assert "<table" in html and "</table>" in html
    assert "match" in html
    assert "rule_decided_baseline_did_not" in html


def test_decision_parity_table_handles_empty():
    html = decision_parity_table(pd.DataFrame())
    assert "no parity data" in html


def test_figure_to_html_chunk_is_non_empty():
    fig = bar_with_baseline([1, 2], ["a", "b"], baseline_value=1.5)
    chunk = figure_to_html_chunk(fig)
    assert isinstance(chunk, str) and len(chunk) > 100
    # Plotly omits its bundle when include_plotlyjs=False
    assert "<div" in chunk


def test_headline_block_renders_three_cells():
    html = headline_block([
        ("rule", "hard_stop", ""),
        ("ΔCR (pp)", "-0.42", "neg"),
        ("days_to_convergence", "23", ""),
    ])
    assert "hard_stop" in html
    assert "-0.42" in html
    assert "neg" in html


def test_wrap_html_full_page():
    fig = bar_with_baseline([1.0, 2.0], ["x", "y"], baseline_value=1.5)
    page = wrap_html(
        sections=[("Section 1", figure_to_html_chunk(fig))],
        page_title="smoke",
        headline_html=headline_block([("k", "v", "")]),
    )
    assert page.startswith("<!DOCTYPE html>")
    assert "Section 1" in page
    assert "cdn.plot.ly" in page
