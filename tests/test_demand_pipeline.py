"""End-to-end test of the M2 demand pipeline on the hand-made network.

One FDOT-like station on North Main Street asks for 900 vehicles per hour
(both directions). The pipeline must produce flows that, once simulated,
deliver that volume (GEH below 5), and must leave hold-out stations without a
target.
"""

from __future__ import annotations

import pytest
import sumolib

from omniflow.demand.fdot import FdotStation
from omniflow.demand.locations import match_fdot_stations
from omniflow.demand.pipeline import (
    DemandInputs,
    build_peak_demand,
    check_calibration,
    targets_for_period,
)
from omniflow.network.area import BoundingBox

TINY_BOX = BoundingBox(south=29.025, west=-81.305, north=29.035, east=-81.295)

pytestmark = pytest.mark.sumo


def inputs_for(net_file, holdout_every=5) -> DemandInputs:
    station = FdotStation(
        "1", "A -> B", 2025, 10000, "C", 9.0, 57.6, 5.0,
        ((29.0302, -81.3000), (29.0318, -81.3000)), None,
    )  # fmt: skip
    net = sumolib.net.readNet(str(net_file))
    links, unmatched = match_fdot_stations([station], net, TINY_BOX, holdout_every)
    return DemandInputs(links=links, unmatched=unmatched, turns=[], pending=[])


def test_targets_cover_the_whole_period_split_by_direction(tiny_net_file):
    edges, turns = targets_for_period(inputs_for(tiny_net_file))
    assert turns == []
    assert len(edges) == 2
    assert all(t.vehicles == round(900 * 1.5 / 2) for t in edges)  # 90 minutes, two directions


def test_hold_out_stations_get_no_target(tiny_net_file):
    edges, _ = targets_for_period(inputs_for(tiny_net_file, holdout_every=1))
    assert edges == []


def test_calibrated_demand_delivers_the_counted_volume(tiny_net_file, tmp_path):
    inputs = inputs_for(tiny_net_file)
    routes = tmp_path / "peak.rou.xml"
    build = build_peak_demand(tiny_net_file, inputs, routes, tmp_path / "work")
    assert build.flows.expected_vehicles == round(900 * 1.5 / 2) * 2
    assert routes.read_text().count("<flow ") == build.flows.flows

    check = check_calibration(tiny_net_file, routes, inputs, (0,), tmp_path / "check", workers=1)
    [row] = check.rows
    assert row.target_veh_h == pytest.approx(900)
    assert row.geh < 5
    assert check.statistics[0].teleports == 0
