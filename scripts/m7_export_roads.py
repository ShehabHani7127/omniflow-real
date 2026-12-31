"""Milestone 7: write the map layers that the web dashboards draw.

Run it from the repository root (seconds; no simulation)::

    uv run python scripts/m7_export_roads.py

Reads ``network/deland.net.xml`` and writes
``results/m7_export/deland_roads.geojson`` (GeoJSON, longitude/latitude), so
the dashboards can draw a street map without any web map service. Then reads
the M5 scenario files in ``network/scenarios/`` and writes
``results/m7_export/deland_scenario_layers.json`` (incident closure, event
origins, emergency routes) for the control center. See ``omniflow.export.roads``.
"""

from __future__ import annotations

import sys
from collections import Counter

from omniflow.export.roads import (
    ROADS_FILE,
    SCENARIO_LAYERS_FILE,
    build_road_layer,
    build_scenario_layers,
    write_road_layer,
    write_scenario_layers,
)
from omniflow.paths import REPO_ROOT


def main() -> int:
    """Build and write the street layer."""
    print("OmniFlow M7: map layers for the dashboards")
    layer = build_road_layer()
    write_road_layer(layer, ROADS_FILE)
    classes = Counter(f["properties"]["road_class"] for f in layer["features"])
    print(
        f"  {len(layer['features'])} street segments: "
        + ", ".join(f"{n} {name}" for name, n in classes.most_common())
    )
    size_kb = ROADS_FILE.stat().st_size / 1024
    print(f"  -> {ROADS_FILE.relative_to(REPO_ROOT).as_posix()} ({size_kb:.0f} kB)")
    layers = build_scenario_layers()
    write_scenario_layers(layers, SCENARIO_LAYERS_FILE)
    print(
        f"  incident: {len(layers['incident']['closed_edges'])} closed edge; "
        f"event: {len(layers['event']['origin_edges'])} origin streets "
        f"(PLACEHOLDER size); emergency: {len(layers['emergency']['vehicles'])} routes"
    )
    print(f"  -> {SCENARIO_LAYERS_FILE.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
