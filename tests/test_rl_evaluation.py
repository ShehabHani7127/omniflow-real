"""Tests for checkpoint selection and the training-progress table (no PyTorch needed)."""

from __future__ import annotations

import csv

import pytest

from omniflow.metrics.core import RunMetrics
from omniflow.rl.evaluation import (
    REFERENCE_SCALE,
    Checkpoint,
    find_checkpoints,
    identical_behaviour,
    select_checkpoints,
    training_progress,
)


def run(name: str, seed: int, delay: float) -> RunMetrics:
    """A run with only the fields selection looks at filled in."""
    return RunMetrics("peak", name, seed, 10, 10, 0, 0, delay, 0.0, 0.0, 0.0, 0, 0, 0)


def test_checkpoint_selection_picks_the_lowest_mean_validation_delay():
    checkpoints = [Checkpoint(0, 10, None), Checkpoint(0, 20, None), Checkpoint(1, 10, None)]
    runs = [run("rl-run0@10", 1, 300), run("rl-run0@10", 2, 100)]  # mean 200
    runs += [run("rl-run0@20", 1, 190), run("rl-run0@20", 2, 190)]  # mean 190: wins
    runs += [run("rl-run1@10", s, 250) for s in (1, 2)]
    selection = select_checkpoints(runs, checkpoints)
    assert selection[0][0].steps == 20 and selection[0][1] == pytest.approx(190)
    assert selection[1][0].steps == 10


def test_checkpoint_selection_prefers_less_training_on_a_tie():
    checkpoints = [Checkpoint(0, 10, None), Checkpoint(0, 20, None)]
    runs = [run("rl-run0@10", 1, 200), run("rl-run0@20", 1, 200)]
    assert select_checkpoints(runs, checkpoints)[0][0].steps == 10


def test_find_checkpoints_reads_run_and_steps_from_the_file_names(tmp_path):
    for name in ("run1/checkpoint_500.zip", "run0/checkpoint_1000.zip", "run0/checkpoint_250.zip",
                 "run0/notes.txt"):  # fmt: skip
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    found = find_checkpoints(tmp_path)
    assert [(c.run, c.steps) for c in found] == [(0, 250), (0, 1000), (1, 500)]
    assert found[0].name == "rl-run0@250"


def test_training_progress_removes_the_effect_of_the_demand_scale(tmp_path):
    # Return = -100 * scale + 10 * quarter: the scale effect must vanish.
    episodes = tmp_path / "episodes.csv"
    with episodes.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["agent_steps", "seed", "scale", "mean_return"])
        for quarter in range(4):
            for scale in (0.6, 0.7, 0.9, 1.0):
                writer.writerow([0, 0, scale, -100 * scale + 10 * quarter])
    progress = training_progress(episodes)
    expected = [-100 * REFERENCE_SCALE + 10 * q for q in range(4)]
    assert progress == pytest.approx(expected)


def test_identical_behaviour_groups_policies_with_equal_results_on_every_seed():
    runs = [run("a", 1, 100), run("a", 2, 200), run("b", 1, 100), run("b", 2, 200)]
    runs += [run("c", 1, 100), run("c", 2, 201)]  # differs on one seed
    assert identical_behaviour(runs, ["a", "b", "c"]) == [["a", "b"]]
