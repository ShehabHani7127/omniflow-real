"""Tests for the M3 report: summary statistics, comparisons and the README block."""

from __future__ import annotations

import pytest

from omniflow.metrics.core import RunMetrics
from omniflow.metrics.report import (
    comparisons,
    read_block,
    render_summary,
    replace_block,
    results_table_markdown,
    summary_table,
    write_summary_csv,
)


def run(controller: str, seed: int, delay: float, throughput: float = 1000.0) -> RunMetrics:
    return RunMetrics(
        scenario="toy", controller=controller, seed=seed, cohort=100, finished=90,
        unfinished=5, not_inserted=5, mean_delay_s=delay, mean_queue_veh=1.0,
        throughput_veh_h=throughput, co2_g_per_veh=200.0, teleports=0, collisions=0,
        emergency_braking=0, phase_changes_per_hour=60.0, main_green_share=0.5,
    )  # fmt: skip


RUNS = [
    *(run("a", s, d) for s, d in enumerate([100, 200, 150, 120, 180])),
    *(run("b", s, d + 30) for s, d in enumerate([100, 200, 150, 120, 180])),
]


def test_summary_and_paired_comparison():
    table = summary_table(RUNS, ["a", "b"])
    assert table[("a", "mean_delay_s")].mean == pytest.approx(150)
    assert table[("a", "incomplete_share")].mean == pytest.approx(0.1)
    rows = {(r[0], r[1], r[2]): r for r in comparisons(RUNS, [("b", "a")])}
    delay = rows[("b", "a", "mean_delay_s")]
    assert delay[5].mean == pytest.approx(30)
    assert delay[6] == "a better"  # b has 30 s more delay on every seed
    assert rows[("b", "a", "throughput_veh_h")][6] == "no clear difference"


def test_readme_block_round_trip(tmp_path):
    write_summary_csv(summary_table(RUNS, ["a", "b"]), tmp_path / "summary.csv")
    table = results_table_markdown(tmp_path / "summary.csv")
    assert "| a | 150 ± " in table
    assert "5 test seeds" in table
    text = "intro\n<!-- begin:m3-results -->\nold\n<!-- end:m3-results -->\nrest\n"
    updated = replace_block(text, "m3-results", table)
    assert read_block(updated, "m3-results") == table
    assert updated.startswith("intro\n") and updated.endswith("rest\n")
    with pytest.raises(ValueError):
        replace_block("no markers", "m3-results", table)


def test_summary_warns_about_over_capacity(tmp_path):
    inputs = tmp_path / "input.xml"
    inputs.write_text("<x/>")
    table = summary_table(RUNS, ["a", "b"])
    text = render_summary(
        runs=RUNS, controllers=["a", "b"], table=table,
        comparison_rows=comparisons(RUNS, [("b", "a")]), seeds=(0, 1, 2, 3, 4),
        inputs={"input.xml": inputs}, sumo_version="1.28.0", direction="southbound",
        scenario_description="toy",
    )  # fmt: skip
    assert "over capacity" in text
    assert "Do not edit by hand" in text
    assert "| a | 150 ± " in text
