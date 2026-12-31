"""Street lines of the study network as GeoJSON, for dashboard maps (M7).

The web dashboard (``dashboard/index.html``) draws the 19 signals on top of
these lines. They come from the committed SUMO network
(``network/deland.net.xml``), so the map needs no web map tiles: it works
offline and sends no request to a map server.

* One line per street segment, from junction centre to junction centre
  (``getRawShape``: the same centrelines as the M1 network map). SUMO stores a
  two-way street twice, one edge per direction, on the same centreline. The
  opposite edge is usually called ``-X`` for ``X``, but it can carry another
  split number (``-190953506#3`` runs against ``190953506#0``), so the two are
  matched by their centreline (the same points in reverse order), not by name.
  The line keeps the edge whose id sorts first; ``back_id`` names the other.
* Coordinates are longitude, then latitude (WGS 84), as GeoJSON (RFC 7946)
  requires, rounded to 6 decimals: about 0.1 m, far finer than a screen pixel.
* Each line carries the short street name ("Woodland Blvd"), its OSM road
  class ("primary", "residential", ...), its speed limit in m/s and number of
  lanes (of edge ``id``, in the direction the line is drawn), ``two_way``, and
  for a two-way line ``back_id`` and ``back_lanes`` (the opposite edge; null
  on a one-way street). The control-center page drives its animated vehicles
  along these lines, so a one-way street is only driven along its line.

The file is rebuilt byte for byte (sorted lines, fixed rounding, LF line
endings), so CI checks it like every other result file.

A second file, the **scenario layers** (``deland_scenario_layers.json``),
holds what the M5 stress scenarios put on the map, read from the committed
scenario files in ``network/scenarios/``: the closed edge of the incident and
its time window, the campus streets the (placeholder-size) event trips start
from, and the edges of the six emergency-vehicle routes. Edges are SUMO edge
ids: each is the ``id`` or the ``back_id`` of one street line.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib

from omniflow.config import ANALYSIS_BEGIN_S, ANALYSIS_END_S, MODELLED_HOUR
from omniflow.metrics.report import fingerprint
from omniflow.network.inventory import short_street_name
from omniflow.paths import (
    DELAND_NET,
    EMERGENCY_ROUTES,
    EVENT_ROUTES,
    EVENT_SPEC,
    INCIDENT_FILE,
    REPO_ROOT,
    RESULTS_DIR,
)
from omniflow.stress.scenarios import read_event_spec

ROADS_FILE = RESULTS_DIR / "m7_export" / "deland_roads.geojson"
SCENARIO_LAYERS_FILE = RESULTS_DIR / "m7_export" / "deland_scenario_layers.json"
COORDINATE_DECIMALS = 6


def _start_clock() -> str:
    """Clock time of simulation second 0: the modelled hour's start minus the warm-up."""
    hours, minutes = (int(part) for part in MODELLED_HOUR[0].split(":"))
    total = hours * 60 + minutes - ANALYSIS_BEGIN_S // 60
    return f"{total // 60:02d}:{total % 60:02d}"


SIMULATION_START_CLOCK = _start_clock()  # "16:15": the analysis hour 900-4500 s is 16:30-17:30


def _road_class(sumo_type: str) -> str:
    """OSM road class from a SUMO edge type: ``highway.primary`` -> ``primary``."""
    return sumo_type.removeprefix("highway.") if sumo_type.startswith("highway.") else "other"


def build_road_layer(net_file: Path = DELAND_NET) -> dict:
    """Read the network and return its streets as a GeoJSON FeatureCollection.

    Args:
        net_file: The SUMO network.

    Returns:
        A dictionary in GeoJSON form. Besides ``type`` and ``features`` it has
        three extra members (allowed by RFC 7946): ``name``, ``generated_by``
        and ``source`` (the network file and its SHA-256 fingerprint).
    """
    net = sumolib.net.readNet(str(net_file))
    features = []
    by_shape: dict[tuple, dict] = {}  # centreline (as drawn) -> its feature
    for edge in sorted(net.getEdges(), key=lambda e: e.getID()):
        coordinates = []
        for x, y in edge.getRawShape():
            lon, lat = net.convertXY2LonLat(x, y)
            coordinates.append(
                [round(float(lon), COORDINATE_DECIMALS), round(float(lat), COORDINATE_DECIMALS)]
            )
        shape = tuple(map(tuple, coordinates))
        kept = by_shape.get(shape[::-1])
        if kept is not None and not kept["properties"]["two_way"]:
            # The opposite direction of a street already kept: record it there.
            kept["properties"].update(
                two_way=True, back_id=edge.getID(), back_lanes=edge.getLaneNumber()
            )
            continue
        feature = {
            "type": "Feature",
            "id": edge.getID(),
            "properties": {
                "name": short_street_name(edge.getName()),
                "road_class": _road_class(edge.getType()),
                "speed_ms": round(float(edge.getSpeed()), 2),
                "lanes": edge.getLaneNumber(),
                "two_way": False,
                "back_id": None,
                "back_lanes": None,
            },
            "geometry": {"type": "LineString", "coordinates": coordinates},
        }
        by_shape[shape] = feature
        features.append(feature)
    return {
        "type": "FeatureCollection",
        "name": "Streets of the OmniFlow Real study network (downtown DeLand, Florida)",
        "generated_by": "scripts/m7_export_roads.py",
        "source": {
            "file": net_file.relative_to(REPO_ROOT).as_posix(),
            "sha256_16": fingerprint(net_file),
        },
        "features": features,
    }


def write_road_layer(layer: dict, geojson_file: Path) -> None:
    """Write the layer with one street per line (small file, readable diffs, LF endings)."""
    lines = ["{"]
    for key, value in layer.items():
        if key != "features":
            lines.append(f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},")
    lines.append('"features": [')
    lines.append(
        ",\n".join(
            json.dumps(feature, separators=(",", ":"), ensure_ascii=False)
            for feature in layer["features"]
        )
    )
    lines.append("]")
    lines.append("}")
    geojson_file.parent.mkdir(parents=True, exist_ok=True)
    geojson_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _source(file: Path) -> dict:
    """A file as the layers name it: repository path and SHA-256 fingerprint."""
    return {"file": file.relative_to(REPO_ROOT).as_posix(), "sha256_16": fingerprint(file)}


def _exponential_rate(period: str) -> float:
    """Vehicles per second of a SUMO flow whose period is written ``exp(rate)``."""
    if not (period.startswith("exp(") and period.endswith(")")):
        raise ValueError(f"expected a period like exp(0.001), got {period!r}")
    return float(period[4:-1])


def build_scenario_layers(
    incident_file: Path = INCIDENT_FILE,
    event_file: Path = EVENT_ROUTES,
    emergency_file: Path = EMERGENCY_ROUTES,
    event_spec: Path = EVENT_SPEC,
) -> dict:
    """Read the M5 scenario files and return what the dashboard map shows of them.

    Args:
        incident_file: The incident's rerouter (``incident.add.xml``).
        event_file: The campus event's flows (``event.rou.xml``).
        emergency_file: The emergency vehicles (``emergency.rou.xml``).
        event_spec: The event size (``data/events/stetson_event.csv``): its
            ``is_placeholder`` flag says whether the size is real data.

    Returns:
        A dictionary: ``incident`` (closed edges, begin and end in simulation
        seconds), ``event`` (origin edges, window, expected number of trips and
        the placeholder flag), ``emergency`` (one entry per vehicle: id, depart
        time and route edges), plus the sources and their fingerprints.
    """
    closures = []
    for interval in ET.parse(incident_file).getroot().iter("interval"):
        closures.append(
            {
                "closed_edges": [c.get("id") for c in interval.iter("closingReroute")],
                "begin_s": float(interval.get("begin")),
                "end_s": float(interval.get("end")),
            }
        )
    if len(closures) != 1:
        raise ValueError(f"{incident_file.name}: expected one closing interval")

    flows = list(ET.parse(event_file).getroot().iter("flow"))
    expected = sum(
        _exponential_rate(f.get("period")) * (float(f.get("end")) - float(f.get("begin")))
        for f in flows
    )
    event = {
        "origin_edges": sorted({f.get("from") for f in flows}),
        "begin_s": min(float(f.get("begin")) for f in flows),
        "end_s": max(float(f.get("end")) for f in flows),
        "expected_trips": round(expected, 1),
        "is_placeholder": read_event_spec(event_spec).is_placeholder,
    }

    vehicles = []
    for vehicle in ET.parse(emergency_file).getroot().iter("vehicle"):
        vehicles.append(
            {
                "id": vehicle.get("id"),
                "depart_s": float(vehicle.get("depart")),
                "edges": vehicle.find("route").get("edges").split(),
            }
        )

    return {
        "name": "Scenario layers of the OmniFlow Real dashboard map (M5 stress scenarios)",
        "generated_by": "scripts/m7_export_roads.py",
        "clock": f"simulation seconds; 0 s = {SIMULATION_START_CLOCK}, the analysis hour "
        f"{ANALYSIS_BEGIN_S}-{ANALYSIS_END_S} s = {MODELLED_HOUR[0]}-{MODELLED_HOUR[1]}",
        "sources": [_source(f) for f in (incident_file, event_file, emergency_file, event_spec)],
        "incident": closures[0],
        "event": event,
        "emergency": {"vehicles": vehicles},
    }


def write_scenario_layers(layers: dict, json_file: Path) -> None:
    """Write the scenario layers as indented JSON with LF line endings."""
    json_file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(layers, indent=1, ensure_ascii=False)
    json_file.write_text(text + "\n", encoding="utf-8", newline="\n")
