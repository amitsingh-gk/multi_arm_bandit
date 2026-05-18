"""Tests for viz/archetype_card.py against the real on-disk TMC archetype."""
from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TMC_BASE = REPO / "archetype_lab" / "archetypes" / "tmc" / "base.json"

pytestmark = pytest.mark.skipif(
    not TMC_BASE.exists(),
    reason="archetype_lab/archetypes/tmc/base.json not present in this checkout",
)


def test_empirical_vs_fitted_trace_is_pure_logic():
    """Pure-logic helper: build a Plotly trace from a series + NormalParams."""
    from shared.archetype_schema import NormalParams
    from viz.archetype_card import empirical_vs_fitted_trace

    fig = empirical_vs_fitted_trace(
        series=[0.50, 0.52, 0.54, 0.51, 0.49],
        fitted=NormalParams(mean=0.512, std=0.02),
        series_label="empirical",
        title="test funnel rate",
        y_label="rate",
    )
    # One scatter trace for the empirical series, plus an hline + hrect shapes.
    assert fig.data, "expected a scatter trace"
    assert fig.data[0].mode == "markers+lines"
    assert list(fig.data[0].y) == [0.50, 0.52, 0.54, 0.51, 0.49]
    # The fitted mean should be encoded as a horizontal line shape.
    shapes = fig.layout.shapes or ()
    assert len(shapes) >= 1, "expected at least one hline/hrect shape for fitted Normal"


def test_render_card_writes_html_to_tmp(tmp_path: Path):
    """Render to tmp; assert size, headline content, all 6 sections, and Plotly bundle."""
    from viz.archetype_card import render_archetype_card

    out_path = tmp_path / "tmc_base.archetype_card.html"
    written = render_archetype_card(TMC_BASE, out_path=out_path)
    assert written == out_path
    assert out_path.exists()

    html = out_path.read_text()
    assert len(html) > 5_000, f"expected >5KB, got {len(html)}"
    # Merchant + meta
    assert "TMC" in html or "The Man Company" in html
    assert "fidelity" in html.lower()
    assert "schema_version" in html
    # Plotly is loaded once via the wrapper's CDN script.
    assert "Plotly" in html or "plotly" in html
    # Section 6 renders a real HTML table from provenance scalars.
    assert "<table" in html
    # All 6 numbered sections present.
    for heading in ("1. Daily volume", "2. Funnel rates", "3. 27-cell",
                    "4. Per-(cell, action)", "5. Historical-weight", "6. Provenance"):
        assert heading in html, f"missing section heading: {heading}"


def test_render_card_default_out_path_is_sibling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """When out_path is omitted, the card lands sibling to the JSON via shared.paths."""
    from viz import archetype_card as mod

    # Run with a copied archetype JSON inside tmp so the canonical sibling lands there.
    fake_archetype_dir = tmp_path / "archetype_lab" / "archetypes" / "tmc"
    fake_archetype_dir.mkdir(parents=True)
    fake_json = fake_archetype_dir / "base.json"
    fake_json.write_text(TMC_BASE.read_text())

    monkeypatch.setattr(mod, "REPO", tmp_path)
    out_path = mod.render_archetype_card(fake_json, out_path=None)
    assert out_path.exists()
    assert out_path.name == "base.archetype_card.html"
    assert out_path.parent == fake_archetype_dir
