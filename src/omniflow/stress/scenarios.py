"""Stress-test scenarios (M5): each disturbance is a SUMO input file.

A disturbance belongs to the scenario, never to a controller, so every
controller faces exactly the same one (DESIGN.md 9.4). Every file here is
generated from the committed network, demand and OSM snapshot, so it can be
rebuilt byte for byte.

* ``incident``: the southbound lane of Woodland Blvd on the first block south
  of New York Ave is closed for 20 minutes (16:50-17:10); drivers reroute.
  Downtown Woodland has one lane per direction, so closing "a lane" closes
  that direction of the block.
* ``event``: extra trips leaving the Stetson campus. **The size is a
  placeholder** until the owner provides real numbers (DESIGN.md 13, item 5);
  it is read from ``data/events/stetson_event.csv``.
* ``emergency``: six emergency vehicles drive the whole corridor, alternating
  southbound and northbound, one every 10 minutes in the analysis hour.
* ``light``: all demand scaled to 60% (SUMO ``--scale``). A hypothetical
  level, not a calibrated scenario: it tests whether the ranking of the
  controllers depends on the network being overloaded.
"""

from __future__ import annotations

import csv
import gzip
import random
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import sumolib

from omniflow.config import ANALYSIS_BEGIN_S, MODELLED_HOUR

#: Woodland Blvd southbound, between New York Ave (#14) and Howry Ave (#17).
INCIDENT_EDGE = "-190953506#3"
#: The closure: 16:50 to 17:10 (simulation seconds).
INCIDENT_BEGIN_S, INCIDENT_END_S = 2100, 3300
#: Emergency vehicles depart at these times (s), alternating directions.
EMERGENCY_DEPARTURES_S = (1200, 1800, 2400, 3000, 3600, 4200)
#: Where Woodland enters and leaves the network, per direction.
WOODLAND_SOUTHBOUND = ("128609882#0", "-1362480811#1")
WOODLAND_NORTHBOUND = ("1362480811#0", "190953449#0")
#: Emergency vehicles drive up to 30% above the speed limit.
EMERGENCY_SPEED_FACTOR = 1.3
#: Demand fraction of the hypothetical light-traffic scenario: chosen by
#: scripts/m5_choose_light_demand.py with ``choose_light_scale`` (record in
#: results/m5_stress/light_demand_probe.csv; a test checks they agree).
LIGHT_DEMAND_SCALE = 0.2
#: OpenStreetMap relation of the Stetson University campus.
CAMPUS_RELATION = "5986685"
#: Random seed and number of origin-destination draws for the event trips.
EVENT_SEED = 7
EVENT_DRAWS = 200
#: Road types that are not campus streets even where they cross the campus.
MAIN_ROAD_TYPES = ("highway.primary", "highway.secondary", "highway.trunk")


@dataclass(frozen=True)
class EventSpec:
    """The event surge, as read from ``data/events/stetson_event.csv``.

    Attributes:
        name: Short name of the event.
        vehicles: Extra vehicles leaving the campus.
        begin_s: First departure (simulation seconds).
        end_s: Last departure (simulation seconds).
        is_placeholder: True while the numbers are not from a real source.
        source: Where the numbers come from.
    """

    name: str
    vehicles: int
    begin_s: int
    end_s: int
    is_placeholder: bool
    source: str


def clock_to_seconds(clock: str) -> int:
    """Simulation seconds of a clock time such as "16:45" (analysis starts at 16:30)."""
    hours, minutes = (int(part) for part in clock.split(":"))
    start_hours, start_minutes = (int(part) for part in MODELLED_HOUR[0].split(":"))
    return ANALYSIS_BEGIN_S + 60 * ((hours - start_hours) * 60 + minutes - start_minutes)


def read_event_spec(csv_file: Path) -> EventSpec:
    """Read the single event row."""
    with csv_file.open(encoding="utf-8", newline="") as handle:
        [row] = list(csv.DictReader(handle))
    return EventSpec(
        name=row["name"],
        vehicles=int(row["vehicles"]),
        begin_s=clock_to_seconds(row["begin"]),
        end_s=clock_to_seconds(row["end"]),
        is_placeholder=row["is_placeholder"].strip().lower() == "true",
        source=row["source"],
    )


def campus_outline(
    osm_snapshot: Path, relation_id: str = CAMPUS_RELATION
) -> list[list[tuple[float, float]]]:
    """The campus boundary: closed rings of (lon, lat) points.

    The relation is a multipolygon; its outer ways are joined end to end into
    as many closed rings as they form (the campus has a separate small parcel).
    """
    with gzip.open(osm_snapshot) as handle:
        root = ET.parse(handle).getroot()
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.iter("node")}
    ways = {w.get("id"): [nd.get("ref") for nd in w.iter("nd")] for w in root.iter("way")}
    [relation] = [r for r in root.iter("relation") if r.get("id") == relation_id]
    pieces = [ways[m.get("ref")] for m in relation.iter("member") if m.get("role") == "outer"]
    rings = []
    while pieces:
        ring = pieces.pop(0)
        while ring[0] != ring[-1]:
            for k, piece in enumerate(pieces):
                if piece[0] == ring[-1]:
                    ring = ring + piece[1:]
                elif piece[-1] == ring[-1]:
                    ring = ring + piece[-2::-1]
                else:
                    continue
                pieces.pop(k)
                break
            else:
                raise ValueError(f"Relation {relation_id}: outer ways do not close into rings")
        rings.append([nodes[ref] for ref in ring])
    return rings


def inside(point: tuple[float, float], ring: list[tuple[float, float]]) -> bool:
    """Ray-casting test: is the point inside the ring?"""
    x, y = point
    result = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            result = not result
    return result


def campus_edges(net: sumolib.net.Net, rings: list[list[tuple[float, float]]]) -> list[str]:
    """Campus streets: passenger edges whose middle lies on campus, main roads excluded."""
    found = []
    for edge in net.getEdges():
        if not edge.allows("passenger") or edge.getType() in MAIN_ROAD_TYPES:
            continue
        shape = edge.getRawShape()
        middle = net.convertXY2LonLat(*shape[len(shape) // 2])
        if any(inside(middle, ring) for ring in rings):
            found.append(edge.getID())
    return sorted(found)


def destination_weights(routes_file: Path) -> dict[str, float]:
    """Where the calibrated demand leaves the network: last edge -> vehicles per second."""
    weights: Counter[str] = Counter()
    for flow in ET.parse(routes_file).getroot().iter("flow"):
        rate = float(flow.get("period").removeprefix("exp(").removesuffix(")"))
        weights[flow.find("route").get("edges").split()[-1]] += rate
    return dict(weights)


def _header(lines: list[str]) -> str:
    body = "\n".join(f"    {line}" for line in lines)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!--\n{body}\n-->'


def write_event_routes(
    net_file: Path, routes_file: Path, osm_snapshot: Path, spec: EventSpec, out_file: Path
) -> Path:
    """Write the event trips: flows from campus streets to the demand's exits.

    Origins are drawn evenly from the campus streets; destinations follow the
    calibrated demand's exits. SUMO routes each trip when it departs.
    """
    net = sumolib.net.readNet(str(net_file))
    origins = campus_edges(net, campus_outline(osm_snapshot))
    weights = destination_weights(routes_file)
    exits = sorted(weights)
    rng = random.Random(EVENT_SEED)
    pairs: Counter[tuple[str, str]] = Counter()
    while sum(pairs.values()) < EVENT_DRAWS:
        origin = rng.choice(origins)
        exit_edge = rng.choices(exits, weights=[weights[e] for e in exits])[0]
        path, _ = net.getShortestPath(net.getEdge(origin), net.getEdge(exit_edge))
        if path and origin != exit_edge:
            pairs[(origin, exit_edge)] += 1
    duration = spec.end_s - spec.begin_s
    warning = (
        ["PLACEHOLDER: the event size is NOT from data. Replace the numbers in",
         "data/events/stetson_event.csv with real ones (DESIGN.md 13, item 5)."]
        if spec.is_placeholder else [f"Source: {spec.source}"]
    )  # fmt: skip
    lines = [
        _header(
            [
                "Built by scripts/m5_stress_tests.py. Do not edit by hand: rebuild it.",
                f"Event '{spec.name}': {spec.vehicles} extra vehicles leave the Stetson campus",
                f"between {spec.begin_s} s and {spec.end_s} s ({len(origins)} campus streets,",
                f"{len(pairs)} origin-destination pairs, seed {EVENT_SEED}).",
                *warning,
            ]
        ),
        "<routes>",
    ]
    for k, ((origin, exit_edge), n) in enumerate(sorted(pairs.items())):
        rate = spec.vehicles * n / EVENT_DRAWS / duration
        lines.append(
            f'    <flow id="event{k}" begin="{spec.begin_s}" end="{spec.end_s}" '
            f'period="exp({rate:.10f})" from="{origin}" to="{exit_edge}" '
            'departLane="best" departSpeed="max"/>'
        )
    lines.append("</routes>\n")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return out_file


def write_incident(net_file: Path, out_file: Path) -> Path:
    """Write the road closure: a rerouter on every edge, closing the incident edge.

    With the rerouter on every edge, a driver whose route uses the closed edge
    picks a new route on entering any edge while the closure lasts.
    """
    net = sumolib.net.readNet(str(net_file))
    edges = " ".join(sorted(e.getID() for e in net.getEdges() if e.allows("passenger")))
    text = (
        _header(
            [
                "Built by scripts/m5_stress_tests.py. Do not edit by hand: rebuild it.",
                f"Incident: edge {INCIDENT_EDGE} (Woodland Blvd southbound, south of New York",
                f"Ave) is closed from {INCIDENT_BEGIN_S} s to {INCIDENT_END_S} s (16:50-17:10).",
            ]
        )
        + "\n<additional>\n"
        + f'    <rerouter id="incident" edges="{edges}">\n'
        + f'        <interval begin="{INCIDENT_BEGIN_S}" end="{INCIDENT_END_S}">\n'
        + f'            <closingReroute id="{INCIDENT_EDGE}"/>\n'
        + "        </interval>\n"
        + "    </rerouter>\n"
        + "</additional>\n"
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8", newline="\n")
    return out_file


def follow_road(net: sumolib.net.Net, first: str, last: str, name: str = "Woodland") -> list[str]:
    """Edges from ``first`` to ``last``, always continuing on the road called ``name``.

    SUMO's fastest route would leave Woodland for parallel streets; an
    emergency run along the corridor must stay on it.
    """
    route = [net.getEdge(first)]
    while route[-1].getID() != last:
        here = route[-1]
        options = [e for e in here.getOutgoing() if name in (e.getName() or "")
                   and e.getToNode() != here.getFromNode() and e not in route]  # fmt: skip
        if len(options) != 1:
            raise ValueError(f"Cannot follow {name} after {here.getID()}: {len(options)} options")
        route.append(options[0])
    return [e.getID() for e in route]


def write_emergency_routes(net_file: Path, out_file: Path) -> Path:
    """Write the emergency vehicles: one every 10 minutes, alternating directions.

    They follow Woodland Blvd end to end, obey traffic lights, and other
    drivers do not pull over (SUMO's bluelight device is not used), so the
    results show only what the signals can do for them.
    """
    net = sumolib.net.readNet(str(net_file))
    routes = {"south": follow_road(net, *WOODLAND_SOUTHBOUND),
              "north": follow_road(net, *WOODLAND_NORTHBOUND)}  # fmt: skip
    lines = [
        _header(
            [
                "Built by scripts/m5_stress_tests.py. Do not edit by hand: rebuild it.",
                "Emergency vehicles along the whole Woodland Blvd corridor.",
            ]
        ),
        "<routes>",
        f'    <vType id="emergency" vClass="emergency" speedFactor="{EMERGENCY_SPEED_FACTOR}" '
        'color="1,0,0"/>',
    ]
    for k, depart in enumerate(EMERGENCY_DEPARTURES_S):
        edges = " ".join(routes["south" if k % 2 == 0 else "north"])
        lines.append(
            f'    <vehicle id="emergency{k}" type="emergency" depart="{depart}" '
            f'departLane="best" departSpeed="max">\n        <route edges="{edges}"/>\n'
            "    </vehicle>"
        )
    lines.append("</routes>\n")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return out_file


def write_scaled_routes(routes_file: Path, scale: float, out_file: Path) -> Path:
    """Copy a Poisson-flow route file with every flow's rate multiplied by ``scale``.

    Thinning a Poisson process (keeping each arrival with probability s) gives
    a Poisson process with rate s times the original, so this is the exact
    "fewer cars of the same kind" scenario. SUMO's ``--scale`` is NOT used:
    it always keeps the first vehicle of every flow, and with thousands of
    flows of about two vehicles each it kept 56% of the vehicles at 0.3
    (scripts/m5_sumo_scale_check.py).
    """
    text = routes_file.read_text(encoding="utf-8")
    pattern = re.compile(r'period="exp\(([0-9.eE+-]+)\)"')

    def scaled(match: re.Match) -> str:
        return f'period="exp({float(match.group(1)) * scale:.10g})"'

    body, count = pattern.subn(scaled, text[text.index("<routes>") :])
    if count == 0 or count != text.count("<flow "):
        raise ValueError(f"Expected one exp() period per flow in {routes_file.name}")
    header = _header(
        [
            "Built by scripts/m5_stress_tests.py. Do not edit by hand: rebuild it.",
            f"HYPOTHETICAL light demand: {routes_file.name} with every flow's rate x {scale}",
            f"({count} flows). Not calibrated: no count says traffic is ever this light.",
        ]
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(header + "\n" + body, encoding="utf-8", newline="\n")
    return out_file


#: Demand fractions tried for the light scenario, highest first.
LIGHT_CANDIDATES = (0.5, 0.4, 0.3, 0.2, 0.1)
#: The validation seed used to choose the light demand (never a test seed).
LIGHT_CHOICE_SEED = 100


def choose_light_scale(rows: list[dict]) -> float | None:
    """The largest candidate fraction at which the network is not overloaded.

    The rule was written down before any run: on the validation seed, under
    every baseline controller, zero teleports and every vehicle of the cohort
    enters the network.

    Args:
        rows: One dict per run with keys scale, teleports and not_inserted.

    Returns:
        The chosen fraction, or None if no candidate passes.
    """
    for scale in sorted({float(r["scale"]) for r in rows}, reverse=True):
        runs = [r for r in rows if float(r["scale"]) == scale]
        if all(int(r["teleports"]) == 0 and int(r["not_inserted"]) == 0 for r in runs):
            return scale
    return None
