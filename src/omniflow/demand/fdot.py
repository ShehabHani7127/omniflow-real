"""Download and read FDOT's published traffic counts (AADT).

The Florida Department of Transportation publishes, for every counted road
segment, the AADT (annual average daily traffic: vehicles per day, both
directions together) and three factors, through its Florida Traffic Online
(FTO) map service:

* **K**: the share of the AADT that occurs in the 30th highest hour of the
  year (a "design hour"), in percent.
* **D**: the share of that hour's traffic in the busier direction, in percent.
  FDOT does not say *which* direction is the busier one.
* **T**: the share of trucks and buses over 24 hours, in percent.

The definitions come from the FDOT AADT metadata published by the Florida
Geographic Data Library (UF GeoPlan). As with the map data, the download is
done once, frozen in git with its fingerprint, and read from the frozen copy.
"""

from __future__ import annotations

import json
import math
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from omniflow.network.area import BoundingBox
from omniflow.network.osm import Fetcher, fetch_url, sha256_hex

#: FDOT's Florida Traffic Online map service.
FTO_SERVICE = "https://gis.fdot.gov/arcgis/rest/services/FTO/fto_PROD/MapServer"

#: The layers we download, by file name: AADT road segments (lines, one record
#: per segment and year) and the three kinds of count sites (points).
FTO_LAYERS: dict[str, int] = {
    "aadt_segments": 7,
    "portable_sites": 5,
    "telemetered_sites_tda": 1,
    "telemetered_sites_non_tda": 3,
}

#: Meaning of the AADT source flag, from the FDOT AADT metadata (FGDL).
#: Flags missing here occur in the data but are not defined in that metadata.
AADT_FLAG_MEANINGS: dict[str, str] = {
    "C": "TTMS (telemetered count station), final",
    "F": "last survey and same-year factors, final",
    "S": "last survey and prior-year factors, interim",
    "X": "cross reference",
}

SNAPSHOT_META = "fdot_snapshot.meta.json"


def layer_query_url(layer: int, bbox: BoundingBox) -> str:
    """Return the query URL for every feature of ``layer`` that touches ``bbox``.

    Geometry is requested in WGS84 longitude/latitude (``outSR=4326``).
    """
    params = {
        "where": "1=1",
        "geometry": bbox.as_lon_lat_string(),
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "*",
        "outSR": "4326",
        "orderByFields": "OBJECTID",
        "f": "json",
    }
    return f"{FTO_SERVICE}/{layer}/query?{urllib.parse.urlencode(params)}"


def download_fdot_snapshot(
    bbox: BoundingBox,
    out_dir: Path,
    *,
    fetch: Fetcher = fetch_url,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, object]:
    """Download the FTO layers for ``bbox`` and freeze them with provenance.

    Writes one JSON file per layer (exactly as the server sent it) and a
    provenance file with the URLs, the download time and each file's SHA-256
    fingerprint.

    Raises:
        RuntimeError: If the server answers with an error instead of features.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, object] = {
        "service": FTO_SERVICE,
        "copyright": "Florida Department of Transportation, Transportation Data & Analytics Office",
        "downloaded_at_utc": now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bbox": {"south": bbox.south, "west": bbox.west, "north": bbox.north, "east": bbox.east},
        "files": {},
    }
    files: dict[str, object] = {}
    for name, layer in FTO_LAYERS.items():
        url = layer_query_url(layer, bbox)
        data = fetch(url)
        parsed = json.loads(data)
        if "error" in parsed or "features" not in parsed:
            raise RuntimeError(f"FTO layer {layer} returned an error: {parsed.get('error')}")
        (out_dir / f"{name}.json").write_bytes(data)
        files[f"{name}.json"] = {
            "url": url,
            "features": len(parsed["features"]),
            "sha256": sha256_hex(data),
        }
    meta["files"] = files
    (out_dir / SNAPSHOT_META).write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return meta


def verify_fdot_snapshot(snapshot_dir: Path) -> dict[str, object]:
    """Check every frozen FTO file against its recorded fingerprint.

    Raises:
        ValueError: If a file was changed after download.
    """
    meta = json.loads((snapshot_dir / SNAPSHOT_META).read_text(encoding="utf-8"))
    for name, info in meta["files"].items():
        actual = sha256_hex((snapshot_dir / name).read_bytes())
        if actual != info["sha256"]:
            raise ValueError(f"{snapshot_dir / name} was changed after download")
    return meta


@dataclass(frozen=True)
class FdotStation:
    """One FDOT count station with its most recent AADT record.

    Attributes:
        cosite: FDOT station number (county + site).
        description: Segment description, "from -> to", as FDOT writes it.
        year: Year of the AADT record used (the most recent available).
        aadt: Vehicles per day, both directions together.
        aadt_flag: Source of the AADT estimate (see ``AADT_FLAG_MEANINGS``).
        k_pct: K factor in percent (30th highest hour).
        d_pct: D factor in percent (peak direction share).
        t_pct: Truck and bus share over 24 hours, in percent.
        segment: The counted road segment as (lat, lon) points.
        site: The station's own position (lat, lon), if FDOT publishes it.
    """

    cosite: str
    description: str
    year: int
    aadt: int
    aadt_flag: str
    k_pct: float
    d_pct: float
    t_pct: float
    segment: tuple[tuple[float, float], ...]
    site: tuple[float, float] | None

    @property
    def design_hour_two_way(self) -> float:
        """Vehicles per hour, both directions, in the design hour: AADT x K."""
        return self.aadt * self.k_pct / 100.0


def _features(snapshot_dir: Path, name: str) -> list[dict[str, object]]:
    data = json.loads((snapshot_dir / f"{name}.json").read_text(encoding="utf-8"))
    return data["features"]


def read_fdot_stations(snapshot_dir: Path) -> list[FdotStation]:
    """Read the frozen snapshot: one station per COSITE, most recent year.

    The station position comes from the count-site layers when the site is
    published there; otherwise it is left empty and the segment is used.
    """
    sites: dict[str, tuple[float, float]] = {}
    for name in ("portable_sites", "telemetered_sites_tda", "telemetered_sites_non_tda"):
        for feature in _features(snapshot_dir, name):
            attributes = feature["attributes"]
            geometry = feature["geometry"]
            sites[str(attributes["COSITE"])] = (float(geometry["y"]), float(geometry["x"]))

    latest: dict[str, dict[str, object]] = {}
    for feature in _features(snapshot_dir, "aadt_segments"):
        attributes = feature["attributes"]
        cosite = str(attributes["COSITE"])
        if cosite not in latest or attributes["YEAR_"] > latest[cosite]["attributes"]["YEAR_"]:
            latest[cosite] = feature

    stations = []
    for cosite, feature in sorted(latest.items()):
        a = feature["attributes"]
        points = tuple(
            (float(lat), float(lon)) for path in feature["geometry"]["paths"] for lon, lat in path
        )
        stations.append(
            FdotStation(
                cosite=cosite,
                description=f"{a['DESC_FRM']} -> {a['DESC_TO']}",
                year=int(a["YEAR_"]),
                aadt=int(a["AADT"]),
                aadt_flag=str(a["AADTFLG"] or "").strip(),
                k_pct=float(a["KFCTR"]),
                d_pct=float(a["DFCTR"]),
                t_pct=float(a["TFCTR"]),
                segment=points,
                site=sites.get(cosite),
            )
        )
    return stations


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance in metres between two (lat, lon) points on the Earth."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(math.sqrt(h))
