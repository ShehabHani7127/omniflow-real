"""Checks on the committed M5 outputs for DeLand (no simulation needed)."""

from __future__ import annotations

import pytest

from omniflow.config import TEST_SEEDS
from omniflow.metrics.report import read_block, read_runs_csv
from omniflow.paths import M3_RESULTS_DIR, M5_RESULTS_DIR, REPO_ROOT
from omniflow.stress.report import read_emergency_csv, read_event_csv, stress_table_markdown

SCENARIOS = ["peak", "incident", "event", "emergency", "light", "emergency-light"]
EMERGENCY = ("emergency", "emergency-light")

pytestmark = pytest.mark.skipif(
    not (M5_RESULTS_DIR / "summary.csv").exists(), reason="M5 results not committed yet"
)


def test_readme_stress_numbers_come_from_the_results_files():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    expected = stress_table_markdown(
        M5_RESULTS_DIR / "summary.csv",
        SCENARIOS,
        "results/m5_stress/summary.csv",
        "scripts/m5_stress_tests.py",
    )
    assert read_block(readme, "m5-results") == expected, (
        "README.md's stress table differs from results/m5_stress/summary.csv: rerun "
        "scripts/m5_stress_tests.py --report-only"
    )


def test_every_controller_ran_every_scenario_and_seed_on_the_same_vehicles():
    runs = read_runs_csv(M5_RESULTS_DIR / "runs.csv")
    controllers = {r.controller for r in runs if r.scenario == "light"}
    for scenario in SCENARIOS[1:]:
        here = [r for r in runs if r.scenario == scenario]
        names = controllers | ({f"{c}+priority" for c in controllers}
                               if scenario in EMERGENCY else set())  # fmt: skip
        assert {(r.controller, r.seed) for r in here} == {
            (c, s) for c in names for s in TEST_SEEDS
        }, scenario
        for seed in TEST_SEEDS:
            assert len({r.cohort for r in here if r.seed == seed}) == 1, (scenario, seed)


def test_disturbances_keep_the_reference_vehicle_set():
    """The closure and the six extra vehicles must not change who else drives."""
    peak = {r.seed: r.cohort for r in read_runs_csv(M3_RESULTS_DIR / "runs.csv")}
    runs = read_runs_csv(M5_RESULTS_DIR / "runs.csv")
    light = {r.seed: r.cohort for r in runs if r.scenario == "light"}
    expected = {
        "incident": lambda seed: peak[seed],
        "emergency": lambda seed: peak[seed] + 6,
        "emergency-light": lambda seed: light[seed] + 6,
    }
    for r in runs:
        if r.scenario in expected:
            assert r.cohort == expected[r.scenario](r.seed), (r.scenario, r.seed)


def test_six_emergency_vehicles_per_run():
    rows = read_emergency_csv(M5_RESULTS_DIR / "emergency_vehicles.csv")
    assert {r["vehicles"] for r in rows} == {6}
    assert {r["scenario"] for r in rows} == set(EMERGENCY)
    for row in rows:
        assert abs(row["mean_delay_s"] - row["mean_wait_s"] - row["mean_loss_s"]) < 0.01


def test_event_split_adds_up_to_the_event_runs_mean_delay():
    """Event vehicles and everyone else together are exactly the run's cohort."""
    runs = {(r.controller, r.seed): r for r in read_runs_csv(M5_RESULTS_DIR / "runs.csv")
            if r.scenario == "event"}  # fmt: skip
    rows = read_event_csv(M5_RESULTS_DIR / "event_vehicles.csv")
    assert {(r["controller"], r["seed"]) for r in rows} == set(runs)
    for row in rows:
        run = runs[(row["controller"], row["seed"])]
        assert row["event_vehicles"] > 0
        assert row["event_vehicles"] + row["other_vehicles"] == run.cohort
        total = (row["event_vehicles"] * row["event_mean_delay_s"]
                 + row["other_vehicles"] * row["other_mean_delay_s"])  # fmt: skip
        assert abs(total / run.cohort - run.mean_delay_s) < 0.01
