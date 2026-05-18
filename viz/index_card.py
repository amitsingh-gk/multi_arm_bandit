"""Single landing page for one merchant's complete visualization set.

`render_index(merchant) -> Path` writes `runs/<m_lower>/index.html` with relative
links to every card type: archetype, V1 baseline simulation, merchant leaderboard,
variant comparison cards (per rule), variant rules cards (per variant), and the
per-(variant × rule) rule-eval drill-down. Missing cards are listed with a
"(not yet generated)" note and the exact CLI to produce them.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from shared.merchant_config import load_merchant_config  # noqa: E402
from shared.paths import RUN_NAME_PATTERN, archetype_card_path  # noqa: E402
from viz._chart_utils import headline_block, wrap_html  # noqa: E402


RULE_NAMES = ["hard_stop", "traffic_convergence", "long_tail_projection"]


def find_latest_card(parent: Path, card_name: str) -> Optional[Path]:
    """Return the latest `<parent>/<run>/<card_name>` that exists, or None."""
    if not parent.is_dir():
        return None
    candidates = sorted(
        p for p in parent.iterdir()
        if p.is_dir() and RUN_NAME_PATTERN.match(p.name) and (p / card_name).exists()
    )
    return (candidates[-1] / card_name) if candidates else None


def _link_or_missing(index_dir: Path, target: Optional[Path], label: str, gen_cmd: str) -> str:
    """Render one row: a working link, or a 'missing' note with the gen CLI."""
    if target is None or not target.exists():
        return (
            f'<li><span class="missing">{label}</span> '
            f'<span class="meta">(not yet generated — run <code>{gen_cmd}</code>)</span></li>'
        )
    rel = _relative(index_dir, target)
    return f'<li><a href="{rel}">{label}</a></li>'


def _relative(from_dir: Path, target: Path) -> str:
    """POSIX-style relative path from from_dir to target (works in HTML hrefs)."""
    from os.path import relpath
    return relpath(target, start=from_dir).replace("\\", "/")


def _discover_variants(variants_root: Path) -> List[str]:
    if not variants_root.is_dir():
        return []
    return sorted(
        d.name for d in variants_root.iterdir()
        if d.is_dir() and not d.name.startswith("_")
    )


def render_index(merchant: str, out_path: Optional[Path] = None) -> Path:
    """Render the merchant's visualization index. Writes `runs/<m_lower>/index.html` by default."""
    cfg = load_merchant_config(merchant, REPO)
    m_lower = cfg.merchant_dir.name.lower()

    if out_path is None:
        out_path = REPO / "runs" / m_lower / "index.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    index_dir = out_path.parent

    # --- Archetype card (lives next to the archetype JSON) ---
    archetype_card = archetype_card_path(REPO, m_lower, "base")
    archetype_target = archetype_card if archetype_card.exists() else None

    # --- V1 baseline simulation card ---
    baseline_root = REPO / "runs" / m_lower / "base" / "baseline"
    simulation_target = find_latest_card(baseline_root, "simulation_card.html")

    # --- Merchant leaderboard + per-rule variant comparison cards ---
    summary_root = REPO / "runs" / m_lower / "variants" / "_summary"
    leaderboard_target = find_latest_card(summary_root, "merchant_leaderboard_card.html")
    measurement_target = find_latest_card(summary_root, "measurement_card.html")
    variant_comp_targets: List[Tuple[str, Optional[Path]]] = [
        (rule, find_latest_card(summary_root, f"variant_comparison_card_{rule}.html"))
        for rule in RULE_NAMES
    ]

    # --- Per variant: variant_rules_card (one per variant; lives in the variant dir) ---
    variants_root = REPO / "runs" / m_lower / "variants"
    variant_names = _discover_variants(variants_root)
    variant_rules_targets: List[Tuple[str, Optional[Path]]] = []
    for v in variant_names:
        p = variants_root / v / "variant_rules_card.html"
        variant_rules_targets.append((v, p if p.exists() else None))

    # --- Per (variant × rule) drill-down: rule_eval_card for each combo ---
    rule_eval_targets: List[Tuple[str, str, Optional[Path]]] = []
    for v in variant_names:
        for rule in RULE_NAMES:
            target = find_latest_card(variants_root / v / rule, "rule_eval_card.html")
            rule_eval_targets.append((v, rule, target))

    # --- Headline counts ---
    n_variants = len(variant_names)
    n_variant_rules_present = sum(1 for _, p in variant_rules_targets if p is not None)
    n_rule_eval_present = sum(1 for _, _, p in rule_eval_targets if p is not None)
    n_rule_eval_total = max(n_variants * len(RULE_NAMES), 1)
    last_updated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    headline_html = headline_block([
        ("merchant", cfg.merchant_name, ""),
        ("variants", str(n_variants), ""),
        ("rules", str(len(RULE_NAMES)), ""),
        ("rule_eval cards present",
         f"{n_rule_eval_present}/{n_rule_eval_total}", ""),
        ("index last rendered", last_updated, ""),
    ])

    # --- Body sections ---
    sections: List[Tuple[str, str]] = []

    sections.append(("1. Archetype",
        "<ul>" + _link_or_missing(
            index_dir, archetype_target, "Archetype fidelity card (vs source merchant)",
            f"python -m viz.cli.archetype_card --merchant {merchant} --name base",
        ) + "</ul>"
    ))

    sections.append(("2. V1 baseline simulation (vs prod)",
        "<ul>" + _link_or_missing(
            index_dir, simulation_target,
            "Latest baseline run — sim vs prod",
            f"python scripts/run_baseline.py --merchant {merchant} && "
            f"python -m viz.cli.simulation_card --merchant {merchant}",
        ) + "</ul>"
    ))

    sections.append(("3. Cross-rule rollup (per merchant)",
        "<ul>"
        + _link_or_missing(
            index_dir, leaderboard_target,
            "Merchant leaderboard — rules ranked by trade-off",
            f"python -m viz.cli.merchant_leaderboard_card --merchant {merchant}",
        )
        + _link_or_missing(
            index_dir, measurement_target,
            "Measurement card — projected ΔCR/Prepaid + convergence similarity",
            f"python scripts/convergence_similarity.py --merchant {merchant} && "
            f"python scripts/net_outcome.py --merchant {merchant} && "
            f"python -m viz.cli.measurement_card --merchant {merchant}",
        )
        + "</ul>"
    ))

    rule_links = "".join(
        _link_or_missing(
            index_dir, t,
            f"{rule} — across all {n_variants} variants",
            f"python -m viz.cli.variant_comparison_card --merchant {merchant} --rule {rule}",
        )
        for rule, t in variant_comp_targets
    )
    sections.append(("4. Per rule — across one merchant's variants",
                     f"<ul>{rule_links}</ul>"))

    if variant_names:
        v_links = "".join(
            _link_or_missing(
                index_dir, t,
                f"{v} — all rules side-by-side",
                f"python -m viz.cli.variant_rules_card --merchant {merchant} --variant {v}",
            )
            for v, t in variant_rules_targets
        )
        sections.append((f"5. Per merchant-variant — across all rules ({n_variant_rules_present}/{n_variants} present)",
                         f"<ul>{v_links}</ul>"))

        re_links = "".join(
            _link_or_missing(
                index_dir, t,
                f"{v} × {rule}",
                f"python -m viz.cli.rule_eval_card --merchant {merchant} --variant {v} --rule {rule}",
            )
            for v, rule, t in rule_eval_targets
        )
        sections.append((f"6. Drill-down: per (variant × rule) — rule_eval_card ({n_rule_eval_present}/{n_rule_eval_total} present)",
                         f"<ul class=\"compact\">{re_links}</ul>"))
    else:
        sections.append(("5. Per merchant-variant — across all rules",
            "<p><em>No variants found under runs/&lt;m&gt;/variants/. Run "
            f"<code>python scripts/run_variants.py --merchant {merchant}</code> first.</em></p>"))

    extra_css = """
    ul { list-style: none; padding-left: 0; }
    ul li { padding: 4px 0; }
    ul.compact { columns: 3; column-gap: 24px; }
    ul.compact li { break-inside: avoid; padding: 2px 0; font-size: 13px; }
    a { color: #1f77b4; text-decoration: none; }
    a:hover { text-decoration: underline; }
    .missing { color: #888; }
    code { background: #f4f4f6; padding: 1px 6px; border-radius: 3px; font-size: 12px; }
    """
    footer_html = (
        f'<p class="meta">All paths are relative to <code>{out_path}</code>. '
        "Re-render this index any time with "
        f"<code>python -m viz.cli.index --merchant {merchant}</code>.</p>"
        f'<style>{extra_css}</style>'
    )

    page_title = f"{cfg.merchant_name} — visualization index"
    html = wrap_html(sections, page_title, headline_html=headline_html, footer_html=footer_html)
    out_path.write_text(html, encoding="utf-8")
    return out_path
