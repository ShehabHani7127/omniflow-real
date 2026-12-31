"""Street lines of the study network as GeoJSON, for dashboard maps (M7).

The web dashboard (``dashboard/index.html``) draws the 19 signals on top of
these lines. They come from the committed SUMO network
(``network/deland.net.xml``), so the map needs no web map tiles: it works
offline and sends no request to a map server.

* One line per street segment, from junction centre to junction centre
  (``getRawShape``: the same centrelines as the M1 network map). SUMO stores a
  two-way street twice, edge ``X`` for one direction and ``-X`` for the other,
  with the same centreline, so only the first of the two is kept.
* Coordinates are longitude, then latitude (WGS 84), as GeoJSON (RFC 7946)
  requires, rounded to 6 decimals: about 0.1 m, far finer than a screen pixel.
* Each line carries the short street name ("Woodland Blvd") and its OSM road
  class ("primary", "residential", ...), which the map uses for line width.

The file is rebuilt byte for byte (sorted lines, fixed rounding, LF line
endings), so CI checks it like every other result file.
"""

from __future__ import annotations

import json
from pathlib import Path

import sumolib

from omniflow.metrics.report import fingerprint
from omniflow.network.inventory import short_street_name
from omniflow.paths import DELAND_NET, REPO_ROOT, RESULTS_DIR

ROADS_FILE = RESULTS_DIR / "m7_export" / "deland_roads.geojson"
COORDINATE_DECIMALS = 6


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
    seen = set()
    for edge in sorted(net.getEdges(), key=lambda e: e.getID()):
        street_key = edge.getID().removeprefix("-")
        if street_key in seen:  # the other direction of a street already kept
            continue
        seen.add(street_key)
        coordinates = []
        for x, y in edge.getRawShape():
            lon, lat = net.convertXY2LonLat(x, y)
            coordinates.append(
                [round(float(lon), COORDINATE_DECIMALS), round(float(lat), COORDINATE_DECIMALS)]
            )
        features.append(
            {
                "type": "Feature",
                "id": edge.getID(),
                "properties": {
                    "name": short_street_name(edge.getName()),
                    "road_class": _road_class(edge.getType()),
                },
                "geometry": {"type": "LineString", "coordinates": coordinates},
            }
        )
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
