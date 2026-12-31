"""Tests for the sensing zones: the same distance from the stop line on every approach."""

from __future__ import annotations

import subprocess

import pytest
import sumolib

from omniflow.control.sensing import downstream_zone, upstream_zone
from omniflow.sumo_tools import sumo_binary

pytestmark = pytest.mark.sumo

# A straight road west -> east: A --60 m-- B --30 m-- C (signal) --30 m-- D --200 m-- E,
# plus a side street S --50 m-- B joining at B. Single lanes.
NODES = """<nodes>
    <node id="A" x="0" y="0" type="priority"/>
    <node id="B" x="60" y="0" type="priority"/>
    <node id="S" x="60" y="50" type="priority"/>
    <node id="C" x="90" y="0" type="traffic_light"/>
    <node id="D" x="120" y="0" type="priority"/>
    <node id="E" x="320" y="0" type="priority"/>
</nodes>
"""
EDGES = """<edges>
    <edge id="AB" from="A" to="B" numLanes="1" speed="13.9"/>
    <edge id="SB" from="S" to="B" numLanes="1" speed="13.9"/>
    <edge id="BC" from="B" to="C" numLanes="1" speed="13.9"/>
    <edge id="CD" from="C" to="D" numLanes="1" speed="13.9"/>
    <edge id="DE" from="D" to="E" numLanes="1" speed="13.9"/>
</edges>
"""


@pytest.fixture(scope="module")
def chain_net(tmp_path_factory):
    folder = tmp_path_factory.mktemp("chain")
    (folder / "n.nod.xml").write_text(NODES)
    (folder / "e.edg.xml").write_text(EDGES)
    net_file = folder / "chain.net.xml"
    subprocess.run(
        [str(sumo_binary("netconvert")), "-n", str(folder / "n.nod.xml"),
         "-e", str(folder / "e.edg.xml"), "-o", str(net_file), "--no-turnarounds", "true",
         "--junctions.corner-detail", "0", "--no-internal-links", "false"],
        check=True, capture_output=True,
    )  # fmt: skip
    return sumolib.net.readNet(str(net_file))


def covered(zone) -> dict[str, float]:
    return {s.lane: round(s.end_m - s.start_m, 1) for s in zone}


def test_a_short_lane_is_extended_upstream_through_ordinary_junctions(chain_net):
    zone = covered(upstream_zone(chain_net, "BC_0", 100.0))
    bc = chain_net.getLane("BC_0").getLength()
    assert zone["BC_0"] == pytest.approx(bc, abs=0.1)
    # The rest of the 100 m continues on both roads that feed BC.
    assert zone["AB_0"] == pytest.approx(
        min(100 - bc, chain_net.getLane("AB_0").getLength()), abs=0.1
    )
    assert zone["SB_0"] == pytest.approx(
        min(100 - bc, chain_net.getLane("SB_0").getLength()), abs=0.1
    )


def test_a_long_enough_lane_is_cut_at_the_range(chain_net):
    zone = upstream_zone(chain_net, "BC_0", 10.0)
    assert len(zone) == 1
    assert zone[0].end_m - zone[0].start_m == pytest.approx(10.0)
    assert not zone[0].whole_lane


def test_downstream_zone_follows_the_road_and_stops_at_the_range(chain_net):
    zone = covered(downstream_zone(chain_net, "CD_0", 100.0))
    cd = chain_net.getLane("CD_0").getLength()
    assert zone["CD_0"] == pytest.approx(cd, abs=0.1)
    assert zone["DE_0"] == pytest.approx(100 - cd, abs=0.1)


def test_zones_stop_at_another_traffic_light(chain_net):
    # Upstream of CD is the signal at C: the zone must not reach into BC.
    assert set(covered(upstream_zone(chain_net, "CD_0", 500.0))) == {"CD_0"}
    # Downstream of BC is the signal at C: the zone must not reach into CD.
    assert set(covered(downstream_zone(chain_net, "BC_0", 500.0))) == {"BC_0"}
