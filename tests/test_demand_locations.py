"""Tests for matching counts to network edges, on the hand-made network.

The tiny network (``conftest.TINY_OSM``) has one signal where "Main Street"
(north-south) crosses "Oak Avenue" (east-west); traffic from the north may
only go straight on.
"""

from __future__ import annotations

import pytest
import sumolib

from omniflow.demand.fdot import FdotStation
from omniflow.demand.locations import (
    approach_of,
    axis_difference_deg,
    bearing_deg,
    densify,
    match_fdot_stations,
    signal_movements,
)
from omniflow.network.area import BoundingBox

TINY_BOX = BoundingBox(south=29.025, west=-81.305, north=29.035, east=-81.295)

pytestmark = pytest.mark.sumo


def station(cosite: str, segment, site=None) -> FdotStation:
    return FdotStation(cosite, "A -> B", 2025, 10000, "C", 9.0, 57.6, 5.0, tuple(segment), site)


NORTH_MAIN = [(29.0302, -81.3000), (29.0318, -81.3000)]
OUTSIDE = [(29.0100, -81.3000), (29.0110, -81.3000)]


@pytest.fixture(scope="module")
def net(tiny_net_file):
    return sumolib.net.readNet(str(tiny_net_file), withPrograms=True)


def test_geometry_helpers():
    assert bearing_deg((0, 0), (0, 1)) == pytest.approx(0)
    assert bearing_deg((0, 0), (1, 0)) == pytest.approx(90)
    assert axis_difference_deg(10, 190) == pytest.approx(0)  # same road, other direction
    assert axis_difference_deg(0, 90) == pytest.approx(90)
    assert densify([(0, 0), (0, 10)], step=4) == [(0, 0), (0, 10 / 3), (0, 20 / 3), (0, 10)]


def test_a_station_matches_both_directions_of_its_road(net):
    [location], unmatched = match_fdot_stations(
        [station("1", NORTH_MAIN, site=(29.0310, -81.3000))], net, TINY_BOX
    )
    assert unmatched == []
    assert location.street == "Main St"
    assert len(location.edges) == 2
    assert {net.getEdge(e).getName() for e in location.edges} == {"North Main Street"}
    assert location.from_site


def test_without_a_station_position_the_segment_middle_is_used(net):
    [location], _ = match_fdot_stations([station("1", NORTH_MAIN)], net, TINY_BOX)
    assert location.street == "Main St"
    assert not location.from_site


def test_stations_outside_the_area_and_duplicates_are_reported(net):
    locations, unmatched = match_fdot_stations(
        [station("1", NORTH_MAIN), station("2", NORTH_MAIN), station("3", OUTSIDE)],
        net,
        TINY_BOX,
    )
    assert [loc.station.cosite for loc in locations] == ["1"]
    reasons = {u.station.cosite: u.reason for u in unmatched}
    assert "duplicate" in reasons["2"]
    assert "outside" in reasons["3"]


def test_every_fifth_matched_station_is_held_out(net):
    segments = [
        [(29.0302, -81.3000), (29.0318, -81.3000)],  # North Main
        [(29.0298, -81.3000), (29.0282, -81.3000)],  # South Main
        [(29.0300, -81.2998), (29.0300, -81.2980)],  # East Oak
        [(29.0300, -81.3002), (29.0300, -81.3020)],  # West Oak
    ]
    locations, _ = match_fdot_stations(
        [station(str(i), s) for i, s in enumerate(segments)], net, TINY_BOX, holdout_every=2
    )
    assert [loc.holdout for loc in locations] == [False, True, False, True]


def test_approaches_and_movements_at_the_signal(net):
    [tls] = net.getTrafficLights()
    movements = signal_movements(net, tls.getID())
    approaches = {approach_of(net.getEdge(m.from_edge)) for m in movements}
    assert approaches == {"N", "E", "S", "W"}
    from_north = {m.movement for m in movements if m.approach == "N"}
    assert from_north == {"through"}  # the only_straight_on restriction
    from_east = {m.movement for m in movements if m.approach == "E"}
    assert from_east == {"left", "through", "right"}
