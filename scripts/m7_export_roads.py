"""Milestone 7: write the street lines that the web dashboard's map draws.

Run it from the repository root (seconds; no simulation)::

    uv run python scripts/m7_export_roads.py

Reads ``network/deland.net.xml`` and writes
``results/m7_export/deland_roads.geojson`` (GeoJSON, longitude/latitude), so
``dashboard/index.html`` can draw a street map without any web map service.
See ``omniflow.export.roads``.
"""

from __future__ import annotations

import sys
from collections import Counter

from omniflow.export.roads import ROADS_FILE, build_road_layer, write_road_layer
from omniflow.paths import REPO_ROOT


def main() -> int:
    """Build and write the street layer."""
    print("OmniFlow M7: street lines for the dashboard map")
    layer = build_road_layer()
    write_road_layer(layer, ROADS_FILE)
    classes = Counter(f["properties"]["road_class"] for f in layer["features"])
    print(
        f"  {len(layer['features'])} street segments: "
        + ", ".join(f"{n} {name}" for name, n in classes.most_common())
    )
    size_kb = ROADS_FILE.stat().st_size / 1024
    print(f"  -> {ROADS_FILE.relative_to(REPO_ROOT).as_posix()} ({size_kb:.0f} kB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
