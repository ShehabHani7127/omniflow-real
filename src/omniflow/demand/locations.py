"""Find the network roads that each traffic count belongs to.

A count is useless until we know *which road in the simulation* it describes.
Two kinds of counts are matched here:

* **FDOT stations** count both directions of a road segment together. They
  are matched by position: the network edge that is closest to the station
  and runs parallel to FDOT's segment, plus the edge in the opposite
  direction.
* **Turning movements** ("from the north, turning left at signal #14") are
  matched through the signal inventory: the approach is the road leading into
  the signal from that compass direction, and the movement is the turn SUMO
  allows from it.

Every match is written to a table, so a person can check it.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from itertools import pairwise

import sumolib

from omniflow.demand.fdot import FdotStation
from omniflow.network.area import BoundingBox
from omniflow.network.inventory import short_street_name

#: How far (metres) a station may be from the road it counts.
MAX_MATCH_DISTANCE_M = 30.0
#: How far (degrees) the road may turn away from FDOT's segment direction.
MAX_BEARING_DIFFERENCE_DEG = 30.0


def bearing_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Compass bearing from point ``a`` to point ``b`` (x east, y north), 0-360."""
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def axis_difference_deg(b1: float, b2: float) -> float:
    """Angle between two lines, ignoring direction (0-90 degrees).

    A road running north and the same road running south are parallel, so
    0 and 180 degrees count as the same line.
    """
    d = abs(b1 - b2) % 180
    return min(d, 180 - d)


def densify(points: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    """Insert points along a polyline so neighbours are at most ``step`` apart.

    Works on any planar coordinates; here, network x/y in metres.
    """
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    for (x0, y0), (x1, y1) in pairwise(points):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1)]
    return out


@dataclass(frozen=True)
class ReferencePoint:
    """Where a station counts, in network coordinates, and which way the road runs.

    Attributes:
        x: Network x coordinate (metres east).
        y: Network y coordinate (metres north).
        bearing: Direction of FDOT's segment at that point (0-360 degrees).
        from_site: True if the point is FDOT's published station position;
            False if it is the middle of the segment's part inside the area.
    """

    x: float
    y: float
    bearing: float
    from_site: bool


def reference_point(
    station: FdotStation, net: sumolib.net.Net, bbox: BoundingBox
) -> ReferencePoint | None:
    """Return where to match a station, or ``None`` if it counts outside the area."""
    xy = [net.convertLonLat2XY(lon, lat) for lat, lon in station.segment]
    dense = densify(xy, step=5.0)
    if len(dense) < 2:
        return None

    def segment_bearing_near(x: float, y: float) -> float:
        i = min(range(len(dense) - 1), key=lambda k: math.dist(dense[k], (x, y)))
        return bearing_deg(dense[i], dense[i + 1])

    if station.site is not None and bbox.contains(*station.site):
        x, y = net.convertLonLat2XY(station.site[1], station.site[0])
        return ReferencePoint(x, y, segment_bearing_near(x, y), from_site=True)

    inside = [bbox.contains(*reversed(net.convertXY2LonLat(px, py))) for px, py in dense]
    best: tuple[int, int] = (0, 0)
    start = None
    for i, flag in enumerate([*inside, False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    if best[1] - best[0] < 4:  # less than about 20 m of the segment inside the area
        return None
    middle = (best[0] + best[1]) // 2
    x, y = dense[middle]
    return ReferencePoint(x, y, segment_bearing_near(x, y), from_site=False)


def _edge_bearing_near(edge: sumolib.net.edge.Edge, x: float, y: float) -> float:
    shape = edge.getRawShape()
    i = min(
        range(len(shape) - 1),
        key=lambda k: math.dist(
            ((shape[k][0] + shape[k + 1][0]) / 2, (shape[k][1] + shape[k + 1][1]) / 2), (x, y)
        ),
    )
    return bearing_deg(shape[i], shape[i + 1])


def opposite_edge(edge: sumolib.net.edge.Edge) -> sumolib.net.edge.Edge | None:
    """Return the edge that runs the other way between the same two junctions."""
    for candidate in edge.getToNode().getOutgoing():
        if candidate.getToNode() == edge.getFromNode() and candidate.getID() != edge.getID():
            return candidate
    return None


def neighbouring_edges(
    net: sumolib.net.Net, x: float, y: float, radius: float
) -> list[tuple[sumolib.net.edge.Edge, float]]:
    """Return ``(edge, distance)`` for every edge within ``radius`` metres of a point.

    sumolib warns that the optional ``rtree`` speed-up library is missing.
    For a network of a few hundred edges the plain search is fast enough, so
    that one warning is silenced here.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Module 'rtree' not available")
        return net.getNeighboringEdges(x, y, radius)


def travel_bearing_difference(b1: float, b2: float) -> float:
    """Angle between two directions of travel (0-180 degrees)."""
    d = abs(b1 - b2) % 360
    return min(d, 360 - d)


@dataclass(frozen=True)
class LinkLocation:
    """An FDOT station matched to network edges.

    Attributes:
        location_id: ``"fdot-<cosite>"``.
        station: The FDOT record.
        edges: The matched edge and, for a two-way road, the opposite edge.
        street: Short OSM name of the matched road, for checking by eye.
        distance_m: Distance from the reference point to the matched edge.
        from_site: Whether FDOT's own station position was used.
        holdout: Kept out of calibration and used only to check it.
    """

    location_id: str
    station: FdotStation
    edges: tuple[str, ...]
    street: str
    distance_m: float
    from_site: bool
    holdout: bool


@dataclass(frozen=True)
class UnmatchedStation:
    """An FDOT station that could not be used, and why."""

    station: FdotStation
    reason: str


def match_fdot_stations(
    stations: list[FdotStation], net: sumolib.net.Net, bbox: BoundingBox, holdout_every: int = 5
) -> tuple[list[LinkLocation], list[UnmatchedStation]]:
    """Match FDOT stations to network edges and choose the hold-out stations.

    Hold-out choice is mechanical, so nobody can pick the easy ones: after
    sorting the matched stations by number, every ``holdout_every``-th one
    (the 5th, 10th, ...) is held out.

    Returns:
        The matched locations and the stations that could not be used.
    """
    matched: list[tuple[FdotStation, tuple[str, ...], str, float, bool]] = []
    unmatched: list[UnmatchedStation] = []
    taken: dict[frozenset[str], str] = {}
    for station in sorted(stations, key=lambda s: s.cosite):
        ref = reference_point(station, net, bbox)
        if ref is None:
            unmatched.append(UnmatchedStation(station, "counted segment lies outside the area"))
            continue
        candidates = [
            (dist, edge)
            for edge, dist in neighbouring_edges(net, ref.x, ref.y, MAX_MATCH_DISTANCE_M)
            if axis_difference_deg(_edge_bearing_near(edge, ref.x, ref.y), ref.bearing)
            <= MAX_BEARING_DIFFERENCE_DEG
        ]
        if not candidates:
            unmatched.append(
                UnmatchedStation(station, f"no parallel road within {MAX_MATCH_DISTANCE_M:.0f} m")
            )
            continue
        dist, edge = min(candidates, key=lambda c: (c[0], c[1].getID()))
        reverse = opposite_edge(edge)
        if reverse is None:
            # A divided road: the other direction is a separate, parallel edge.
            heading = _edge_bearing_near(edge, ref.x, ref.y)
            others = [
                (d, e)
                for d, e in candidates
                if travel_bearing_difference(_edge_bearing_near(e, ref.x, ref.y), heading)
                >= 180 - MAX_BEARING_DIFFERENCE_DEG
            ]
            reverse = min(others, key=lambda c: (c[0], c[1].getID()))[1] if others else None
        edges = tuple(sorted([edge.getID()] + ([reverse.getID()] if reverse else [])))
        key = frozenset(edges)
        if key in taken:
            unmatched.append(
                UnmatchedStation(station, f"same road as station {taken[key]} (duplicate)")
            )
            continue
        taken[key] = station.cosite
        matched.append((station, edges, short_street_name(edge.getName()), dist, ref.from_site))

    locations = [
        LinkLocation(
            location_id=f"fdot-{station.cosite}",
            station=station,
            edges=edges,
            street=street or "(unnamed)",
            distance_m=round(dist, 1),
            from_site=from_site,
            holdout=(i % holdout_every == holdout_every - 1),
        )
        for i, (station, edges, street, dist, from_site) in enumerate(matched)
    ]
    return locations, unmatched


# --------------------------------------------------------------------------
# Turning movements at signals
# --------------------------------------------------------------------------

#: Compass approach: where vehicles come FROM, given their direction of travel.
APPROACHES = ("N", "E", "S", "W")
#: SUMO movement codes mapped to the words used in count sheets.
MOVEMENTS = {"s": "through", "l": "left", "L": "left", "r": "right", "R": "right", "t": "uturn"}


def approach_of(edge: sumolib.net.edge.Edge) -> str:
    """Return the compass approach of an edge leading into a junction.

    A vehicle travelling south (bearing about 180 degrees) comes *from the
    north*, so its approach is "N".
    """
    shape = edge.getRawShape()
    travel = bearing_deg(shape[-2], shape[-1])
    return APPROACHES[int(((travel + 180) % 360 + 45) // 90) % 4]


@dataclass(frozen=True)
class Movement:
    """One turning movement at a signal, as network edges.

    Attributes:
        approach: Where vehicles come from ("N", "E", "S" or "W").
        movement: "through", "left", "right" or "uturn".
        from_edge: The road leading into the signal.
        to_edge: The road the movement leads onto.
    """

    approach: str
    movement: str
    from_edge: str
    to_edge: str


def signal_movements(net: sumolib.net.Net, tls_id: str) -> list[Movement]:
    """List every turning movement a traffic light controls, by approach."""
    tls = net.getTLS(tls_id)
    seen: set[tuple[str, str]] = set()
    movements = []
    for edge in sorted(tls.getEdges(), key=lambda e: e.getID()):
        approach = approach_of(edge)
        for to_edge, connections in sorted(edge.getOutgoing().items(), key=lambda i: i[0].getID()):
            direction = connections[0].getDirection()
            key = (edge.getID(), to_edge.getID())
            if key in seen or direction not in MOVEMENTS:
                continue
            seen.add(key)
            movements.append(
                Movement(approach, MOVEMENTS[direction], edge.getID(), to_edge.getID())
            )
    return movements
