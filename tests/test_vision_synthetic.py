"""The counting logic against SUMO's own answers (M6, no video needed)."""

from __future__ import annotations

from collections import Counter

import pytest

from omniflow.vision.counting import covered_intervals, interval_counts
from omniflow.vision.movements import COMPLETE, ENTERED_ONLY, track_movements
from omniflow.vision.synthetic import camera, simulate_tracks, synthetic_setup

pytestmark = pytest.mark.sumo


def test_the_pretend_camera_keeps_straight_lines_straight():
    a, b, c = camera(0, 0), camera(10, 20), camera(20, 40)  # three points on one line
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    assert abs(cross) < 1e-6
    assert synthetic_setup().lines[0].a != synthetic_setup().lines[0].b


@pytest.mark.parametrize(("step_s", "jitter_px"), [(1.0, 0.0), (2.0, 10.0)])
def test_every_simulated_vehicle_gets_sumos_movement(tmp_path, step_s, jitter_px):
    run = simulate_tracks(tmp_path, seed=3, step_s=step_s, jitter_px=jitter_px)
    moves = track_movements(run.points, run.setup)
    assert len(moves) == len(run.truth) > 200
    assert {m.status for m in moves} == {COMPLETE}
    assert {m.track_id: (m.approach, m.movement) for m in moves} == run.truth
    # All twelve movements of the toy intersection were driven and found.
    assert len(set(run.truth.values())) == 12


def test_counts_per_interval_add_up_to_the_vehicles_that_entered_in_it(tmp_path):
    run = simulate_tracks(tmp_path, seed=1)
    moves = track_movements(run.points, run.setup)
    intervals = covered_intervals(run.setup, run.duration_s)  # 16:30-16:45 and 16:45-17:00
    assert len(intervals) == 2
    known, unknown = interval_counts(moves, run.setup, intervals, set(run.truth.values()))
    assert unknown == []
    first = Counter(run.truth[m.track_id] for m in moves if m.entry_s < 900)
    assert {(c.approach, c.movement): c.vehicles for c in known if c.begin_s == intervals[0][0]} \
        == {k: first.get(k, 0) for k in set(run.truth.values())}  # fmt: skip
    assert sum(c.vehicles for c in known) == len(moves)


def test_a_missed_exit_is_reported_not_guessed(tmp_path):
    # One position every 3 s: some vehicles leave the picture between two
    # positions after crossing the exit line, so their exit is never seen.
    run = simulate_tracks(tmp_path, seed=0, step_s=3.0)
    moves = track_movements(run.points, run.setup)
    status = Counter(m.status for m in moves)
    assert status[ENTERED_ONLY] > 0
    assert all((m.approach, m.movement) == run.truth[m.track_id]
               for m in moves if m.status == COMPLETE)  # fmt: skip
