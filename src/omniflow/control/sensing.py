"""What an adaptive controller can see: vehicles within a fixed distance of the stop line.

DESIGN.md section 6.1 requires every controller to sense traffic **at the same
distance from the stop line**, and section 7.3 says what that distance stands
for: what a camera at the intersection could watch.

A SUMO lane is often much shorter than that distance: netconvert cuts a road
wherever a side street, a turn pocket or a lane change begins. On Woodland
Blvd the lanes that end at the corridor signals have a median length of only
27 m, while side streets have long lanes. Counting the vehicles on "the
lane" would therefore see a few cars on Woodland and a long queue on the side
street, even when both queues reach equally far back. So a sensing **zone**
follows the road upstream (for incoming traffic) or downstream (for leaving
traffic) through ordinary junctions until it is ``SENSING_RANGE_M`` long, and
stops at the next traffic light, whose own zone begins there.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import sumolib

#: How far from the stop line a controller can see (m): about one downtown
#: block (the downtown Woodland signals are roughly 100 m apart), and a range
#: a camera mounted at the intersection can plausibly cover.
SENSING_RANGE_M = 100.0


@dataclass(frozen=True)
class Segment:
    """A stretch of one lane, from ``start_m`` to ``end_m`` along the lane."""

    lane: str
    start_m: float
    end_m: float
    whole_lane: bool


def _is_signal(node: sumolib.net.node.Node) -> bool:
    return node.getType().startswith("traffic_light")


def upstream_zone(net: sumolib.net.Net, lane_id: str, range_m: float) -> tuple[Segment, ...]:
    """The stretch of road within ``range_m`` before the end of ``lane_id``.

    Follows every lane that feeds into it, through junctions without a
    traffic light, until the distance is covered.
    """
    segments: list[Segment] = []
    seen: set[str] = set()

    def walk(lane: sumolib.net.lane.Lane, remaining: float) -> None:
        if lane.getID() in seen or remaining <= 0:
            return
        seen.add(lane.getID())
        length = lane.getLength()
        start = max(0.0, length - remaining)
        segments.append(Segment(lane.getID(), start, length, start == 0.0))
        junction = lane.getEdge().getFromNode()
        if length >= remaining or _is_signal(junction):
            return
        for feeder in lane.getIncoming():
            walk(feeder, remaining - length)

    walk(net.getLane(lane_id), range_m)
    return tuple(segments)


def downstream_zone(net: sumolib.net.Net, lane_id: str, range_m: float) -> tuple[Segment, ...]:
    """The stretch of road within ``range_m`` after the start of ``lane_id``.

    Follows every lane it leads to, through junctions without a traffic
    light, until the distance is covered.
    """
    segments: list[Segment] = []
    seen: set[str] = set()

    def walk(lane: sumolib.net.lane.Lane, remaining: float) -> None:
        if lane.getID() in seen or remaining <= 0:
            return
        seen.add(lane.getID())
        length = lane.getLength()
        end = min(length, remaining)
        segments.append(Segment(lane.getID(), 0.0, end, end == length))
        junction = lane.getEdge().getToNode()
        if length >= remaining or _is_signal(junction):
            return
        for connection in lane.getOutgoing():
            walk(connection.getToLane(), remaining - length)

    walk(net.getLane(lane_id), range_m)
    return tuple(segments)


@dataclass(frozen=True)
class SensingZones:
    """Upstream zones of incoming lanes and downstream zones of outgoing lanes."""

    upstream: dict[str, tuple[Segment, ...]]
    downstream: dict[str, tuple[Segment, ...]]


def build_sensing_zones(
    net_file: Path, incoming: set[str], outgoing: set[str], range_m: float = SENSING_RANGE_M
) -> SensingZones:
    """Build the zones for the given incoming and outgoing lanes of the signals."""
    net = sumolib.net.readNet(str(net_file))
    return SensingZones(
        upstream={lane: upstream_zone(net, lane, range_m) for lane in sorted(incoming)},
        downstream={lane: downstream_zone(net, lane, range_m) for lane in sorted(outgoing)},
    )


class ZoneCounter:
    """Counts vehicles in zones during one simulation step, reading each lane once."""

    def __init__(self, conn: ModuleType) -> None:
        """Start an empty cache for the current step of the simulation ``conn``."""
        self.conn = conn
        self._positions: dict[str, list[float]] = {}

    def _lane_positions(self, lane: str) -> list[float]:
        if lane not in self._positions:
            ids = self.conn.lane.getLastStepVehicleIDs(lane)
            self._positions[lane] = [self.conn.vehicle.getLanePosition(v) for v in ids]
        return self._positions[lane]

    def count(self, zone: tuple[Segment, ...]) -> int:
        """Number of vehicles whose front is inside the zone."""
        total = 0
        for segment in zone:
            if segment.whole_lane:
                total += self.conn.lane.getLastStepVehicleNumber(segment.lane)
            else:
                total += sum(
                    segment.start_m <= p <= segment.end_m
                    for p in self._lane_positions(segment.lane)
                )
        return total
