"""Checks on the committed M4 outputs for DeLand (no simulation, no PyTorch needed)."""

from __future__ import annotations

import csv

from omniflow.config import TEST_SEEDS, VALIDATION_SEEDS
from omniflow.metrics.report import read_block, read_runs_csv, results_table_markdown
from omniflow.paths import M3_RESULTS_DIR, REPO_ROOT, RESULTS_DIR
from omniflow.rl.evaluation import find_checkpoints

M4 = RESULTS_DIR / "m4_rl"


def test_readme_rl_numbers_come_from_the_results_files():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    expected = results_table_markdown(
        M4 / "summary.csv", "results/m4_rl/summary.csv", "scripts/m4_evaluate_rl.py"
    )
    assert read_block(readme, "m4-results") == expected, (
        "README.md's RL table differs from results/m4_rl/summary.csv: rerun "
        "scripts/m4_evaluate_rl.py --report-only"
    )


def test_every_run_is_tested_on_every_test_seed_with_the_baselines_vehicles():
    rl = read_runs_csv(M4 / "runs.csv")
    baselines = read_runs_csv(M3_RESULTS_DIR / "runs.csv")
    with (M4 / "selected_checkpoints.csv").open(encoding="utf-8", newline="") as handle:
        runs = [int(row["run"]) for row in csv.DictReader(handle)]
    assert len(runs) == 3
    assert {(r.controller, r.seed) for r in rl} == {
        (f"rl-run{run}", seed) for run in runs for seed in TEST_SEEDS
    }
    for seed in TEST_SEEDS:
        assert len({r.cohort for r in rl + baselines if r.seed == seed}) == 1


def test_checkpoints_were_chosen_on_validation_seeds_only():
    validation = read_runs_csv(M4 / "validation_runs.csv")
    assert {r.seed for r in validation} == set(VALIDATION_SEEDS)
    checkpoints = find_checkpoints(RESULTS_DIR / "models" / "m4")
    assert {c.name for c in checkpoints} <= {r.controller for r in validation}
    with (M4 / "selected_checkpoints.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            assert (REPO_ROOT / row["checkpoint"]).exists()


def test_rl_summary_warns_about_over_capacity_and_reports_every_run():
    summary = (M4 / "summary.md").read_text(encoding="utf-8")
    assert "over capacity" in summary
    for run in range(3):
        assert f"| rl-run{run} |" in summary
