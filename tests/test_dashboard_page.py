"""The two web pages and their map layers (M7).

``dashboard/index.html`` is the traffic control center (an animated digital
twin); ``dashboard/report.html`` is the scientific dashboard. Both were checked
in a real browser (Chromium): no console error, no blocked request, the
self-check agreeing with the export, phone and desktop layouts. These tests
guard what could break silently later:

* the committed street layer and scenario layers equal fresh builds;
* the street layer is GeoJSON inside the study area, each street once;
* every edge a scenario uses is on the map, and the emergency routes connect;
* each page declares the export format it understands, and it matches;
* neither page loads anything from other servers or inserts data as HTML;
* they read the files the scripts write, from where they are;
* the control center's scenario, metric and controller ids exist in the export,
  and its clock agrees with the layers;
* their tables of Student t values are right.
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest
import sumolib
from scipy import stats

from omniflow.export.dashboard import SCHEMA_VERSION
from omniflow.export.roads import (
    ROADS_FILE,
    SCENARIO_LAYERS_FILE,
    SIMULATION_START_CLOCK,
    build_road_layer,
    build_scenario_layers,
    write_road_layer,
    write_scenario_layers,
)
from omniflow.network.area import DELAND_STUDY_AREA
from omniflow.paths import DELAND_NET, REPO_ROOT, RESULTS_DIR

CONTROL_CENTER = REPO_ROOT / "dashboard" / "index.html"
REPORT_PAGE = REPO_ROOT / "dashboard" / "report.html"
PAGES = pytest.mark.parametrize("page", [CONTROL_CENTER, REPORT_PAGE], ids=lambda p: p.name)
EXPORT_FILE = RESULTS_DIR / "m7_export" / "omniflow_dashboard.json"


def _js_constant(page: Path, name: str) -> str:
    match = re.search(rf"const {name} = (.+?);", page.read_text(encoding="utf-8"), re.S)
    assert match, f"{page.name} no longer defines {name}"
    return match.group(1).strip()


def _export() -> dict:
    return json.loads(EXPORT_FILE.read_text(encoding="utf-8"))


def _road_ids() -> set[str]:
    layer = json.loads(ROADS_FILE.read_text(encoding="utf-8"))
    ids = set()
    for feature in layer["features"]:
        ids.add(feature["id"])
        if feature["properties"]["back_id"] is not None:
            ids.add(feature["properties"]["back_id"])
    return ids


# --------------------------------------------------------------------------- map layers


def test_committed_road_layer_is_up_to_date(tmp_path: Path) -> None:
    fresh = tmp_path / "roads.geojson"
    write_road_layer(build_road_layer(), fresh)
    assert ROADS_FILE.read_bytes() == fresh.read_bytes(), (
        "rerun: uv run python scripts/m7_export_roads.py"
    )


def test_committed_scenario_layers_are_up_to_date(tmp_path: Path) -> None:
    fresh = tmp_path / "layers.json"
    write_scenario_layers(build_scenario_layers(), fresh)
    assert SCENARIO_LAYERS_FILE.read_bytes() == fresh.read_bytes(), (
        "rerun: uv run python scripts/m7_export_roads.py"
    )


def test_road_layer_is_geojson_inside_the_study_area_with_each_street_once() -> None:
    layer = json.loads(ROADS_FILE.read_text(encoding="utf-8"))
    assert layer["type"] == "FeatureCollection"
    box, margin = DELAND_STUDY_AREA, 0.0005  # about 50 m: netconvert keeps junction centres
    names, shapes, edge_ids = set(), set(), []
    for feature in layer["features"]:
        assert feature["type"] == "Feature"
        assert feature["geometry"]["type"] == "LineString"
        coordinates = feature["geometry"]["coordinates"]
        assert len(coordinates) >= 2
        for lon, lat in coordinates:  # GeoJSON order: longitude first
            assert box.west - margin <= lon <= box.east + margin
            assert box.south - margin <= lat <= box.north + margin
        properties = feature["properties"]
        names.add(properties["name"])
        assert properties["speed_ms"] > 0 and properties["lanes"] >= 1
        assert properties["two_way"] == (properties["back_id"] is not None)
        assert (properties["back_lanes"] is not None) == properties["two_way"]
        shape = tuple(map(tuple, coordinates))
        assert shape not in shapes and shape[::-1] not in shapes, "a street is drawn twice"
        shapes.add(shape)
        edge_ids.append(feature["id"])
        if properties["back_id"] is not None:
            edge_ids.append(properties["back_id"])
    assert {"Woodland Blvd", "New York Ave"} <= names
    assert len(set(edge_ids)) == len(edge_ids), "an edge appears on two lines"


def test_scenario_layers_use_only_edges_on_the_map_and_connected_routes() -> None:
    layers = json.loads(SCENARIO_LAYERS_FILE.read_text(encoding="utf-8"))
    on_map = _road_ids()
    used = list(layers["incident"]["closed_edges"]) + list(layers["event"]["origin_edges"])
    for vehicle in layers["emergency"]["vehicles"]:
        used += vehicle["edges"]
    assert used and set(used) <= on_map, sorted(set(used) - on_map)[:5]
    net = sumolib.net.readNet(str(DELAND_NET))
    for vehicle in layers["emergency"]["vehicles"]:
        edges = [net.getEdge(e) for e in vehicle["edges"]]
        for here, there in itertools.pairwise(edges):
            assert here.getToNode() == there.getFromNode(), f"{vehicle['id']}: route breaks"
    # The incident window lies inside the analysis hour the page animates.
    begin, end = _export()["experiment"]["analysis_window_s"]
    assert begin <= layers["incident"]["begin_s"] < layers["incident"]["end_s"] <= end
    assert layers["event"]["is_placeholder"] is True, "event size is real now: update the page"


# --------------------------------------------------------------------------- both pages


@PAGES
def test_page_understands_the_current_export_format(page: Path) -> None:
    supported = json.loads(_js_constant(page, "SUPPORTED_SCHEMA"))
    assert supported == ".".join(SCHEMA_VERSION.split(".")[:2]), (
        f"the export format changed: update {page.name}, then SUPPORTED_SCHEMA"
    )


@PAGES
def test_page_loads_nothing_from_other_servers(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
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


@PAGES
def test_page_never_inserts_data_as_html(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert risky not in html, f"{risky}: insert text from the data files with textContent"


@PAGES
def test_page_reads_the_files_the_scripts_write(page: Path) -> None:
    wanted = [("DEFAULT_DATA_URL", EXPORT_FILE), ("DEFAULT_ROADS_URL", ROADS_FILE)]
    if page == CONTROL_CENTER:
        wanted.append(("DEFAULT_LAYERS_URL", SCENARIO_LAYERS_FILE))
    for name, target in wanted:
        relative = json.loads(_js_constant(page, name))
        assert not re.match(r"[a-z]+:", relative), f"{name} must be a relative path"
        assert (page.parent / relative).resolve() == target.resolve()
        assert target.exists()


@PAGES
def test_page_student_t_table_matches_scipy(page: Path) -> None:
    table = json.loads(_js_constant(page, "T975"))
    assert len(table) == 30
    for df, value in enumerate(table, start=1):
        assert value == round(float(stats.t.ppf(0.975, df)), 6)
    assert float(_js_constant(page, "Z975")) == float(stats.norm.ppf(0.975))


def test_pages_link_to_each_other() -> None:
    assert 'href="report.html"' in CONTROL_CENTER.read_text(encoding="utf-8")
    assert 'href="index.html"' in REPORT_PAGE.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- control center


def test_control_center_ids_exist_in_the_export() -> None:
    export = _export()
    scenarios = {s["id"] for s in export["scenarios"]}
    controllers = {c["id"] for c in export["controllers"]}
    metrics = {m["id"] for m in export["metrics"]}
    page = CONTROL_CENTER
    choices = re.findall(r'id: "([\w-]+)"', _js_constant(page, "SCENARIO_CHOICES"))
    assert choices == ["peak", "light", "incident", "event"]
    assert set(choices) <= scenarios
    ev_map = json.loads(re.sub(r"(\w+):", r'"\1":', _js_constant(page, "EV_SCENARIO")))
    assert set(ev_map) == set(choices) and set(ev_map.values()) <= scenarios
    kpis = re.findall(r'(?:metric|extra): "(\w+)"', _js_constant(page, "KPI_DEFS"))
    assert len(kpis) == 6 and set(kpis) <= metrics
    # The animation reads these two network averages for its signal timing.
    assert {"phase_changes_per_hour", "main_green_share"} <= metrics
    assert json.loads(_js_constant(page, "REFERENCE")) in controllers
    # Every base controller has a "+priority" twin for the emergency panel.
    base = {c["id"] for c in export["controllers"] if not c["emergency_priority"]}
    assert {f"{c}+priority" for c in base} <= controllers


def test_control_center_clock_agrees_with_the_layers() -> None:
    assert json.loads(_js_constant(CONTROL_CENTER, "SIM_START_CLOCK")) == SIMULATION_START_CLOCK
    layers = json.loads(SCENARIO_LAYERS_FILE.read_text(encoding="utf-8"))
    assert f"0 s = {SIMULATION_START_CLOCK}" in layers["clock"]


def test_control_center_draws_for_the_screen_and_states_what_is_illustration() -> None:
    html = CONTROL_CENTER.read_text(encoding="utf-8")
    assert "devicePixelRatio" in html  # sharp on high-density screens
    assert "not a replay of SUMO" in html  # the honesty label in the footer
    assert "Per-intersection results were not recorded" in html
