"""Tests of the vision counting logic (M6). None of them needs ultralytics."""

from __future__ import annotations

import pytest
import sumolib

from omniflow.demand.counts import read_turning_counts
from omniflow.demand.locations import signal_movements
from omniflow.network.inventory import read_signal_inventory
from omniflow.paths import DELAND_NET
from omniflow.vision.accuracy import compare, read_tally, summarise
from omniflow.vision.counting import (
    count_rows,
    covered_intervals,
    holdout_flags,
    interval_counts,
    merge_signal_rows,
    read_count_rows,
    write_count_rows,
)
from omniflow.vision.movements import (
    COMPLETE,
    ENTERED_ONLY,
    EXITED_ONLY,
    NO_CROSSING,
    TrackMovement,
    TrackPoint,
    classify_track,
    crossing_fraction,
    track_movements,
    turn,
)
from omniflow.vision.report import render_video_summary
from omniflow.vision.tracks import read_tracks, write_tracks
from omniflow.vision.video_setup import (
    CountingLine,
    VideoSetup,
    clock_to_seconds,
    read_video_setup,
    seconds_to_clock,
    write_video_setup,
)

# A plain top-down picture: intersection centre at (100, 100), y grows downwards,
# so north is up. Each counting line is 40 px from the centre.
SETUP = VideoSetup(
    video="test.mp4",
    signal_no=14,
    count_date="2027-01-20",
    start_clock="16:25:00",
    centre=(100.0, 100.0),
    lines=(
        CountingLine("N", (80.0, 60.0), (120.0, 60.0)),
        CountingLine("E", (140.0, 80.0), (140.0, 120.0)),
        CountingLine("S", (80.0, 140.0), (120.0, 140.0)),
        CountingLine("W", (60.0, 80.0), (60.0, 120.0)),
    ),
)


def path(track_id: int, xy: list[tuple[float, float]], t0: float = 0.0) -> list[TrackPoint]:
    """A track through the given pixels, one point per second."""
    return [TrackPoint(track_id, t0 + k, x, y) for k, (x, y) in enumerate(xy)]


def test_clock_conversions():
    assert clock_to_seconds("16:30") == 59400
    assert clock_to_seconds("16:30:07.5") == 59407.5
    assert seconds_to_clock(59400) == "16:30"
    assert seconds_to_clock(59407.4, with_seconds=True) == "16:30:07"
    for bad in ("25:00", "16:60", "4.30pm", "16:30:61"):
        with pytest.raises(ValueError):
            clock_to_seconds(bad)


def test_crossing_fraction():
    a, b = (0.0, 0.0), (10.0, 0.0)
    assert crossing_fraction((5.0, -1.0), (5.0, 3.0), a, b) == pytest.approx(0.25)
    assert crossing_fraction((5.0, 1.0), (5.0, 3.0), a, b) is None  # same side
    assert crossing_fraction((15.0, -1.0), (15.0, 1.0), a, b) is None  # beside the segment
    # Touching the line and turning back is not a crossing.
    assert crossing_fraction((5.0, 1.0), (5.0, 0.0), a, b) is None


def test_turns_follow_the_compass():
    # Coming from the north (driving south): east is on the left.
    assert [turn("N", x) for x in "ESWN"] == ["left", "through", "right", "uturn"]
    assert [turn("E", x) for x in "SWNE"] == ["left", "through", "right", "uturn"]
    assert turn("W", "N") == "left" and turn("S", "E") == "right"


def test_a_left_turn_from_the_north():
    track = path(1, [(95, 20), (95, 55), (95, 70), (100, 95), (120, 105), (150, 105), (180, 105)])
    m = classify_track(track, SETUP)
    assert (m.status, m.approach, m.exit_leg, m.movement) == (COMPLETE, "N", "E", "left")
    # It crossed the N line (y = 60) between t = 1 (y 55) and t = 2 (y 70): at t = 1 + 5/15.
    assert m.entry_s == pytest.approx(1 + 5 / 15)


def test_wobbling_on_a_line_does_not_change_the_movement():
    # A car stops on the N line and its box jitters across it, then it goes straight on.
    wobble = [(95, 58), (95, 61), (95, 59), (95, 62), (95, 58), (95, 61)]
    track = path(2, [(95, 20), *wobble, (95, 100), (95, 145), (95, 190)])
    m = classify_track(track, SETUP)
    assert (m.status, m.approach, m.exit_leg, m.movement) == (COMPLETE, "N", "S", "through")


def test_incomplete_tracks_are_reported_not_counted():
    lost = classify_track(path(3, [(95, 20), (95, 70), (95, 90)]), SETUP)
    late = classify_track(path(4, [(110, 120), (110, 150)]), SETUP)
    parked = classify_track(path(5, [(10, 10), (12, 10)]), SETUP)
    assert (lost.status, lost.approach) == (ENTERED_ONLY, "N")
    assert (late.status, late.exit_leg) == (EXITED_ONLY, "S")
    assert parked.status == NO_CROSSING


def test_track_movements_groups_points_by_track_in_any_order():
    left = path(7, [(95, 20), (95, 70), (100, 95), (120, 105), (150, 105)])
    right = path(3, [(20, 105), (70, 105), (95, 120), (95, 150)])  # from W to S: right
    moves = track_movements(list(reversed(left + right)), SETUP)
    assert [(m.track_id, m.movement) for m in moves] == [(3, "right"), (7, "left")]


def test_video_setup_round_trip_and_checks(tmp_path):
    write_video_setup(SETUP, tmp_path / "setup.json")
    assert read_video_setup(tmp_path / "setup.json") == SETUP
    bad = {
        "count_date": "20/01/2027",
        "lines": SETUP.lines[:1],
        "centre": (100.0, 60.0),  # on the N line
    }
    for field, value in bad.items():
        broken = VideoSetup(**{**SETUP.__dict__, field: value})
        with pytest.raises(ValueError):
            broken.check()


def test_tracks_file_round_trip(tmp_path):
    points = path(9, [(1.25, 2.5), (3.0, 4.0)], t0=0.5)
    assert write_tracks(points, tmp_path / "tracks.csv") == 2
    back = read_tracks(tmp_path / "tracks.csv")
    assert [(p.track_id, p.time_s, p.label) for p in back] == [(9, 0.5, "car"), (9, 1.5, "car")]
    assert back[0].x == pytest.approx(1.2, abs=0.06)


def test_only_fully_covered_intervals_are_counted():
    # Video from 16:25 for 70 minutes covers the whole modelled hour.
    assert len(covered_intervals(SETUP, 70 * 60)) == 4
    # Starting at 16:31 for an hour misses 16:30-16:45 only.
    late = VideoSetup(**{**SETUP.__dict__, "start_clock": "16:31:00"})
    assert [seconds_to_clock(b) for b, _ in covered_intervals(late, 3600)] == [
        "16:45",
        "17:00",
        "17:15",
    ]


def test_interval_counts_keep_zeros_and_separate_movements_the_network_lacks():
    start = SETUP.start_s
    moves = [
        TrackMovement(1, "car", COMPLETE, "N", "S", "through", clock_to_seconds("16:31") - start),
        TrackMovement(2, "car", COMPLETE, "N", "S", "through", clock_to_seconds("16:46") - start),
        TrackMovement(3, "car", COMPLETE, "N", "E", "left", clock_to_seconds("16:50") - start),
        TrackMovement(4, "car", ENTERED_ONLY, "N", "", "", clock_to_seconds("16:32") - start),
        TrackMovement(5, "car", COMPLETE, "N", "S", "through", clock_to_seconds("16:20") - start),
    ]
    intervals = covered_intervals(SETUP, 70 * 60)
    known, unknown = interval_counts(moves, SETUP, intervals, {("N", "through"), ("S", "through")})
    through_n = [c.vehicles for c in known if c.approach == "N"]
    assert through_n == [1, 1, 0, 0]  # track 5 is before the hour, track 4 incomplete
    assert [c.vehicles for c in known if c.approach == "S"] == [0, 0, 0, 0]
    assert [(c.approach, c.movement, c.vehicles) for c in unknown] == [("N", "left", 1)]


def test_count_rows_round_trip(tmp_path):
    intervals = covered_intervals(SETUP, 70 * 60)
    known, _ = interval_counts([], SETUP, intervals, {("N", "through")})
    rows = count_rows(known, setup=SETUP, intersection="X", source="video test.mp4",
                      holdout={("N", "through"): True})  # fmt: skip
    write_count_rows(rows, tmp_path / "counts.csv")
    back = read_count_rows(tmp_path / "counts.csv")
    assert [r["begin"] for r in back] == ["16:30", "16:45", "17:00", "17:15"]
    assert {r["holdout"] for r in back} == {"true"} and {r["vehicles"] for r in back} == {"0"}


def test_merge_replaces_one_signal_and_keeps_the_others():
    existing = [
        {"signal_no": "14", "n": 1},
        {"signal_no": "12", "n": 2},
        {"signal_no": "14", "n": 3},
    ]
    new = [{"signal_no": "14", "n": 9}]
    assert merge_signal_rows(existing, 14, new) == [new[0], existing[1]]
    assert merge_signal_rows(existing, 2, new) == [*existing, new[0]]


@pytest.mark.sumo
def test_merged_video_counts_pass_the_calibration_rules(tmp_path):
    """A full hour of video rows for signal #14 is read like a hand count."""
    net = sumolib.net.readNet(str(DELAND_NET))
    signals = read_signal_inventory(DELAND_NET)
    tls = next(s.tls_id for s in signals if s.signal_no == 14)
    expected = {(m.approach, m.movement) for m in signal_movements(net, tls)}
    known, _ = interval_counts([], SETUP, covered_intervals(SETUP, 70 * 60), expected)
    rows = count_rows(known, setup=SETUP, intersection="Woodland Blvd & New York Ave",
                      source="video test.mp4")  # fmt: skip
    template = [
        {"count_id": f"tmc-14-{a}-{m}", "signal_no": "14", "intersection": "x", "approach": a,
         "movement": m, "begin": "16:30", "end": "17:30", "vehicles": "", "count_date": "",
         "source": "to be counted", "is_placeholder": "true", "holdout": "false", "notes": ""}
        for a, m in sorted(expected)
    ]  # fmt: skip
    assert holdout_flags(template, 14) == dict.fromkeys(expected, False)
    write_count_rows(merge_signal_rows(template, 14, rows), tmp_path / "tm.csv")
    counts, pending = read_turning_counts(tmp_path / "tm.csv", net, signals)
    assert pending == [] and {c.vehicles_per_hour for c in counts} == {0}
    assert len(counts) == len(expected)


def test_hand_tally_is_compared_window_by_window(tmp_path):
    start = SETUP.start_s
    tally = tmp_path / "tally.csv"
    tally.write_text(
        "approach,movement,begin,end,vehicles,counted_by,notes\n"
        "N,through,16:30:00,16:40:00,3,owner,\n"
        "N,left,16:30:00,16:40:00,2,owner,\n"
        "S,through,16:30:00,16:40:00,0,owner,\n",
        encoding="utf-8",
    )
    at = clock_to_seconds("16:35") - start
    moves = [
        TrackMovement(1, "car", COMPLETE, "N", "S", "through", at),
        TrackMovement(2, "car", COMPLETE, "N", "S", "through", at),
        TrackMovement(3, "car", COMPLETE, "N", "E", "left", at),
        TrackMovement(4, "car", COMPLETE, "N", "E", "left", clock_to_seconds("16:41") - start),
        TrackMovement(5, "car", ENTERED_ONLY, "N", "", "", at),
    ]
    rows = read_tally(tally, SETUP, 70 * 60)
    comparisons = compare(rows, moves, SETUP)
    assert [(c.approach, c.movement, c.hand, c.automatic) for c in comparisons] == [
        ("N", "left", 2, 1),
        ("N", "through", 3, 2),
        ("S", "through", 0, 0),
    ]
    assert comparisons[0].abs_percent_error == 50 and comparisons[2].abs_percent_error is None
    summary = summarise(comparisons, moves, SETUP)
    assert (summary.hand_total, summary.automatic_total, summary.abs_difference_total) == (5, 3, 2)
    assert summary.weighted_abs_percent_error == 40 and summary.incomplete_tracks == 1


@pytest.mark.parametrize(
    "row",
    [
        "X,through,16:30,16:40,3,,",  # unknown leg
        "N,through,16:10,16:20,3,,",  # before the video starts (16:25)
        "N,through,16:30,16:40,three,,",  # not a number
    ],
)
def test_bad_hand_tally_rows_are_refused(tmp_path, row):
    tally = tmp_path / "tally.csv"
    tally.write_text("approach,movement,begin,end,vehicles,counted_by,notes\n" + row + "\n")
    with pytest.raises(ValueError):
        read_tally(tally, SETUP, 70 * 60)


def test_video_summary_lists_counts_unknown_movements_and_accuracy():
    intervals = covered_intervals(SETUP, 70 * 60)
    at = clock_to_seconds("16:35") - SETUP.start_s
    moves = [
        TrackMovement(1, "car", COMPLETE, "N", "S", "through", at),
        TrackMovement(2, "truck", COMPLETE, "N", "E", "left", at),
        TrackMovement(3, "car", EXITED_ONLY, "", "S", "", at),
    ]
    known, unknown = interval_counts(moves, SETUP, intervals, {("N", "through")})
    text = render_video_summary(setup=SETUP, info={"duration_s": 4200}, intersection="X",
                                movements=moves, known=known, unknown=unknown)  # fmt: skip
    assert "| N | through | 1 | 0 | 0 | 0 | 1 |" in text
    assert "## Movements seen that the network does not have" in text and "| N | left |" in text
    assert "| exited only | 1 |" in text and "car 1, truck 1" in text


def test_detection_helpers_need_no_ultralytics(tmp_path):
    from omniflow.vision.detect import sha256_of, stride_for

    assert (stride_for(30), stride_for(12.5), stride_for(5)) == (3, 1, 1)
    (tmp_path / "f").write_bytes(b"abc")
    assert sha256_of(tmp_path / "f").startswith("ba7816bf")
