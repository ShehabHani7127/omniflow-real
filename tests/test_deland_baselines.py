"""Checks on the committed M3 outputs for DeLand (no simulation needed)."""

from __future__ import annotations

import csv

from omniflow.control.baselines import CONTROLLER_NAMES, build_baseline_plans
from omniflow.metrics.report import read_block, results_table_markdown
from omniflow.paths import (
    ACTUATED_PROGRAMS,
    DELAND_NET,
    DEMAND_DIR,
    FIXED_TIME_PROGRAMS,
    M3_RESULTS_DIR,
    REPO_ROOT,
)


def test_readme_numbers_come_from_the_results_files():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    expected = results_table_markdown(M3_RESULTS_DIR / "summary.csv")
    assert read_block(readme, "m3-results") == expected, (
        "README.md's results table differs from results/m3_baselines/summary.csv: "
        "rerun scripts/run_baselines.py"
    )


def test_committed_signal_programs_rebuild_identically(tmp_path):
    design = build_baseline_plans(
        DELAND_NET,
        DEMAND_DIR / "peak.rou.xml",
        tmp_path / "fixed.add.xml",
        tmp_path / "act.add.xml",
    )
    assert (tmp_path / "fixed.add.xml").read_bytes() == FIXED_TIME_PROGRAMS.read_bytes()
    assert (tmp_path / "act.add.xml").read_bytes() == ACTUATED_PROGRAMS.read_bytes()
    assert len(design.corridor) == 9
    assert design.direction in ("southbound", "northbound")


def test_results_cover_every_controller_and_test_seed():
    with (M3_RESULTS_DIR / "runs.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    pairs = {(r["controller"], int(r["seed"])) for r in rows}
    assert pairs == {(c, s) for c in CONTROLLER_NAMES for s in range(10)}
    for seed in range(10):  # the same vehicles for every controller on a seed
        assert len({r["cohort"] for r in rows if int(r["seed"]) == seed}) == 1


def test_summary_carries_the_over_capacity_warning():
    text = (M3_RESULTS_DIR / "summary.md").read_text(encoding="utf-8")
    assert "over capacity" in text
    assert "Do not edit by hand" in text
