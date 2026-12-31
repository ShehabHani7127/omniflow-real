"""The web dashboard (``dashboard/index.html``) and its street layer (M7).

The page itself was checked in a real browser (Chromium): no console error, no blocked
request, its self-check agreeing with the export, phone and desktop layouts. These tests
guard what could break silently later:

* the committed street layer equals a fresh build from the committed network;
* the street layer is GeoJSON inside the study area, each street once;
* the page declares the export format it understands, and it matches the export;
* the page loads nothing from other servers and never inserts data as HTML;
* it reads the files the scripts write, from where they are;
* its table of Student t values is right.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from scipy import stats

from omniflow.export.dashboard import SCHEMA_VERSION
from omniflow.export.roads import ROADS_FILE, build_road_layer, write_road_layer
from omniflow.network.area import DELAND_STUDY_AREA
from omniflow.paths import REPO_ROOT, RESULTS_DIR

PAGE = REPO_ROOT / "dashboard" / "index.html"
EXPORT_FILE = RESULTS_DIR / "m7_export" / "omniflow_dashboard.json"


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _js_constant(name: str) -> str:
    match = re.search(rf"const {name} = (.+?);", _page(), re.S)
    assert match, f"dashboard/index.html no longer defines {name}"
    return match.group(1).strip()


def test_committed_road_layer_is_up_to_date(tmp_path: Path) -> None:
    fresh = tmp_path / "roads.geojson"
    write_road_layer(build_road_layer(), fresh)
    assert ROADS_FILE.read_bytes() == fresh.read_bytes(), (
        "rerun: uv run python scripts/m7_export_roads.py"
    )


def test_road_layer_is_geojson_inside_the_study_area_with_each_street_once() -> None:
    layer = json.loads(ROADS_FILE.read_text(encoding="utf-8"))
    assert layer["type"] == "FeatureCollection"
    box, margin = DELAND_STUDY_AREA, 0.0005  # about 50 m: netconvert keeps junction centres
    names = set()
    for feature in layer["features"]:
        assert feature["type"] == "Feature"
        assert feature["geometry"]["type"] == "LineString"
        coordinates = feature["geometry"]["coordinates"]
        assert len(coordinates) >= 2
        for lon, lat in coordinates:  # GeoJSON order: longitude first
            assert box.west - margin <= lon <= box.east + margin
            assert box.south - margin <= lat <= box.north + margin
        names.add(feature["properties"]["name"])
    assert {"Woodland Blvd", "New York Ave"} <= names
    ids = [feature["id"] for feature in layer["features"]]
    assert len({i.removeprefix("-") for i in ids}) == len(ids), "a two-way street appears twice"


def test_page_understands_the_current_export_format() -> None:
    supported = json.loads(_js_constant("SUPPORTED_SCHEMA"))
    assert supported == ".".join(SCHEMA_VERSION.split(".")[:2]), (
        "the export format changed: update dashboard/index.html, then SUPPORTED_SCHEMA"
    )


def test_page_loads_nothing_from_other_servers() -> None:
    html = _page()
    external = re.compile(
        r"<(script|link|img|iframe|source|video|audio|object|embed)\b[^>]*\b(src|href|data)"
        r"\s*=\s*[\"']?(https?:)?//",
        re.I,
    )
    assert not external.search(html), "the page must work offline and contact no other server"
    assert not re.search(r"@import|url\(\s*[\"']?(https?:)?//", html, re.I)
    # The Content-Security-Policy makes the browser enforce it as well.
    assert "default-src 'none'" in html
    assert "connect-src 'self'" in html


def test_page_never_inserts_data_as_html() -> None:
    html = _page()
    for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert risky not in html, f"{risky}: insert text from the data files with textContent"


def test_page_reads_the_files_the_scripts_write() -> None:
    for name, target in (("DEFAULT_DATA_URL", EXPORT_FILE), ("DEFAULT_ROADS_URL", ROADS_FILE)):
        relative = json.loads(_js_constant(name))
        assert not re.match(r"[a-z]+:", relative), f"{name} must be a relative path"
        assert (PAGE.parent / relative).resolve() == target.resolve()
        assert target.exists()


def test_page_student_t_table_matches_scipy() -> None:
    table = json.loads(_js_constant("T975"))
    assert len(table) == 30
    for df, value in enumerate(table, start=1):
        assert value == round(float(stats.t.ppf(0.975, df)), 6)
    assert float(_js_constant("Z975")) == float(stats.norm.ppf(0.975))
