"""Tests for the run metrics, on hand-written SUMO output files."""

from __future__ import annotations

import pytest

from omniflow.metrics.core import compute_metrics

# Analysis hour [900, 4500), run ends at 5400.
TRIPINFO = """<tripinfos>
    <tripinfo id="early" depart="100.00" departDelay="0.00" arrival="400.00" timeLoss="50.00">
        <emissions CO2_abs="9000000"/></tripinfo>
    <tripinfo id="finished" depart="1000.00" departDelay="10.00" arrival="1300.00"
        timeLoss="90.00">
        <emissions CO2_abs="300000"/></tripinfo>
    <tripinfo id="unfinished" depart="2000.00" departDelay="20.00" arrival="-1.00"
        timeLoss="400.00">
        <emissions CO2_abs="500000"/></tripinfo>
    <tripinfo id="never_entered" depart="-1" departDelay="1400.00" arrival="-1.00" timeLoss="0.00">
        <emissions CO2_abs="0"/></tripinfo>
    <tripinfo id="late" depart="4400.00" departDelay="200.00" arrival="4600.00" timeLoss="10.00">
        <emissions CO2_abs="100000"/></tripinfo>
</tripinfos>
"""
LANEDATA = """<meandata><interval begin="900" end="4500">
    <edge id="a"><lane id="a_0" waitingTime="7200"/><lane id="a_1" waitingTime="0"/></edge>
    <edge id="b"><lane id="b_0" waitingTime="99999"/></edge>
</interval></meandata>
"""
STATISTICS = """<statistics>
    <teleports total="2"/><safety collisions="0" emergencyBraking="1"/>
</statistics>
"""


@pytest.fixture
def metrics(tmp_path):
    for name, text in (("t.xml", TRIPINFO), ("l.xml", LANEDATA), ("s.xml", STATISTICS)):
        (tmp_path / name).write_text(text)
    return compute_metrics(
        scenario="toy", controller="x", seed=0, tripinfo=tmp_path / "t.xml",
        lanedata=tmp_path / "l.xml", statistics=tmp_path / "s.xml",
        queue_lanes={"a_0", "a_1"}, sim_end_s=5400,
    )  # fmt: skip


def test_cohort_is_defined_by_scheduled_departure(metrics):
    # "late" departed at 4400 but was scheduled at 4200: in. "never_entered" was
    # scheduled at 5400 - 1400 = 4000: in. "early": out.
    assert metrics.cohort == 4
    assert (metrics.finished, metrics.unfinished, metrics.not_inserted) == (2, 1, 1)
    assert metrics.incomplete_share == 0.5


def test_delay_includes_waiting_outside_the_network(metrics):
    expected = ((90 + 10) + (400 + 20) + (0 + 1400) + (10 + 200)) / 4
    assert metrics.mean_delay_s == pytest.approx(expected)


def test_throughput_counts_arrivals_in_the_hour(metrics):
    assert metrics.throughput_veh_h == 1  # only "finished" arrived inside [900, 4500)


def test_co2_and_queue_and_health(metrics):
    assert metrics.co2_g_per_veh == pytest.approx((300 + 500 + 0 + 100) / 4)
    assert metrics.mean_queue_veh == pytest.approx((7200 / 3600 + 0) / 2)  # lane b_0 not counted
    assert (metrics.teleports, metrics.collisions, metrics.emergency_braking) == (2, 0, 1)
