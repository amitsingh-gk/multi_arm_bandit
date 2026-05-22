"""Tests for viz/index_card.py."""
from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def test_find_latest_card_picks_most_recent_with_card(tmp_path: Path):
    """find_latest_card filters by RUN_NAME_PATTERN AND requires the card filename to exist."""
    from viz.index_card import find_latest_card

    (tmp_path / "2026-05-12_run_01").mkdir()
    (tmp_path / "2026-05-12_run_01" / "wanted.html").write_text("x")
    (tmp_path / "2026-05-13_run_05").mkdir()  # newer but missing the card
    (tmp_path / "2026-05-12_run_02").mkdir()
    (tmp_path / "2026-05-12_run_02" / "wanted.html").write_text("y")
    (tmp_path / "not_a_run_dir").mkdir()      # ignored by pattern

    latest = find_latest_card(tmp_path, "wanted.html")
    assert latest is not None
    assert latest.parent.name == "2026-05-12_run_02"


def test_find_latest_card_returns_none_if_no_matches(tmp_path: Path):
    from viz.index_card import find_latest_card

    (tmp_path / "2026-05-12_run_01").mkdir()
    # The dir matches the pattern, but the card filename is absent.
    assert find_latest_card(tmp_path, "missing.html") is None
    # Parent dir does not exist at all.
    assert find_latest_card(tmp_path / "ghost", "x.html") is None


@pytest.mark.skipif(
    not (REPO / "data" / "TMC" / "config.json").exists(),
    reason="data/TMC/config.json not present in this checkout",
)
def test_render_index_writes_html_for_tmc(tmp_path: Path):
    """End-to-end: against the real TMC config, render an index page to a tmp dir."""
    from viz.index_card import render_index

    out = render_index("TMC", out_path=tmp_path / "index.html")
    assert out.exists()
    html = out.read_text()
    assert len(html) > 3_000, f"expected >3KB, got {len(html)}"
    # Major section headings + at least one variant grouping marker should be present.
    for needle in (
        "Archetype",
        "V1 baseline",
        "Cross-rule rollup",
        "Per rule",
        "Per merchant-variant",
        "Drill-down",
    ):
        assert needle in html, f"missing section heading: {needle!r}"


def test_render_index_lists_missing_cards_with_gen_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """When no cards exist, the index still renders and shows the gen commands."""
    from viz import index_card as mod

    # Point REPO at a fake repo with just the data/TMC config so render_index can resolve merchant.
    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "data" / "TMC").mkdir(parents=True)
    # Symlink the real config so merchant resolution works without copying.
    (fake_repo / "data" / "TMC" / "config.json").symlink_to(REPO / "data" / "TMC" / "config.json")

    monkeypatch.setattr(mod, "REPO", fake_repo)
    out = mod.render_index("TMC", out_path=fake_repo / "runs" / "tmc" / "index.html")
    html = out.read_text()
    # Page is rendered.
    assert "<html" in html
    # Missing-card class is present (no real cards in fake_repo).
    assert 'class="missing"' in html
    # Generation commands are surfaced so the user knows what to run.
    assert "python -m viz.cli.archetype_card" in html
    assert "python -m viz.cli.simulation_card" in html
