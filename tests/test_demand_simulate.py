"""Tests for counting passages, reading run statistics and finding where vehicles got stuck."""

from __future__ import annotations

import pytest

from omniflow.demand.simulate import count_passages, read_statistics, teleport_lanes

VEHROUTES = """<routes>
    <vehicle id="a" depart="0">
        <route edges="e1 e2 e3" exitTimes="890 910 950"/>
    </vehicle>
    <vehicle id="b" depart="100">
        <route edges="e1 e2" exitTimes="200 4600"/>
    </vehicle>
    <vehicle id="c" depart="4000">
        <route edges="e1 e2 e3" exitTimes="4100 -1 -1"/>
    </vehicle>
    <vehicle id="d" depart="1000">
        <routeDistribution>
            <route edges="e9" exitTimes="-1"/>
            <route edges="e1 e3" exitTimes="1200 1300"/>
        </routeDistribution>
    </vehicle>
</routes>
"""


def test_only_passages_inside_the_window_are_counted(tmp_path):
    path = tmp_path / "vehroutes.xml"
    path.write_text(VEHROUTES)
    counts = count_passages(path, begin=900, end=4500)
    assert counts.edges == {"e2": 1, "e3": 2, "e1": 2}
    assert counts.turns == {("e2", "e3"): 1, ("e1", "e3"): 1, ("e1", "e2"): 1}


STATISTICS = """<statistics>
    <vehicles loaded="100" inserted="90" running="5" waiting="10"/>
    <teleports total="3" jam="1" yield="2" wrongLane="0"/>
    <safety collisions="0" emergencyStops="0" emergencyBraking="0"/>
    <vehicleTripStatistics count="90" duration="120.5" timeLoss="40.25" departDelay="3"/>
</statistics>
"""


def test_run_statistics(tmp_path):
    path = tmp_path / "statistics.xml"
    path.write_text(STATISTICS)
    stats = read_statistics(path)
    assert (stats.loaded, stats.inserted, stats.waiting, stats.teleports) == (100, 90, 10, 3)
    assert stats.mean_time_loss_s == pytest.approx(40.25)


def test_teleports_are_counted_by_reason_and_edge(tmp_path):
    path = tmp_path / "warnings.txt"
    lines = [
        "Warning: Teleporting vehicle 'p1.0'; waited too long (yield), lane='-12#3_0', time=7.",
        "Warning: Vehicle 'p1.0' ends teleporting on edge '7', time=863.00.",
        "Warning: Teleporting vehicle 'p2.0'; waited too long (yield), lane='-12#3_1', time=9.",
        "Warning: Teleporting vehicle 'p3.0'; waited too long (jam), lane=':J5_2_0', time=9.",
    ]
    path.write_text("\n".join(lines) + "\n")
    assert teleport_lanes(path) == {("yield", "-12#3"): 2, ("jam", ":J5_2"): 1}
