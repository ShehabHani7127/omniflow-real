"""Tests for downloading and reading FDOT AADT data (no network access)."""

from __future__ import annotations

import json
import re

import pytest

from omniflow.demand.fdot import (
    download_fdot_snapshot,
    haversine_m,
    read_fdot_stations,
    verify_fdot_snapshot,
)
from omniflow.network.area import BoundingBox

TINY_BOX = BoundingBox(south=29.025, west=-81.305, north=29.035, east=-81.295)

SEGMENTS = {
    "features": [
        {
            "attributes": {"COSITE": 795008, "YEAR_": 2024, "DESC_FRM": "A ST", "DESC_TO": "B ST",
                           "AADT": 20000, "AADTFLG": "S", "KFCTR": 9, "DFCTR": 55, "TFCTR": 5},
            "geometry": {"paths": [[[-81.3000, 29.0290], [-81.3000, 29.0310]]]},
        },
        {
            "attributes": {"COSITE": 795008, "YEAR_": 2025, "DESC_FRM": "A ST", "DESC_TO": "B ST",
                           "AADT": 18000, "AADTFLG": "C", "KFCTR": 9, "DFCTR": 57.6, "TFCTR": 6},
            "geometry": {"paths": [[[-81.3000, 29.0290], [-81.3000, 29.0310]]]},
        },
        {
            "attributes": {"COSITE": 790001, "YEAR_": 2025, "DESC_FRM": "C ST", "DESC_TO": "D ST",
                           "AADT": 1000, "AADTFLG": "T", "KFCTR": 10, "DFCTR": 60, "TFCTR": 2},
            "geometry": {"paths": [[[-81.3040, 29.0300], [-81.3020, 29.0300]]]},
        },
    ]
}  # fmt: skip
SITES = {"features": [{"attributes": {"COSITE": 795008}, "geometry": {"x": -81.3, "y": 29.03}}]}
EMPTY = {"features": []}
BY_LAYER = {"7": SEGMENTS, "5": SITES, "1": EMPTY, "3": EMPTY}


def fake_fetch(url: str) -> bytes:
    layer = re.search(r"MapServer/(\d+)/query", url).group(1)
    return json.dumps(BY_LAYER[layer]).encode()


@pytest.fixture
def snapshot(tmp_path):
    download_fdot_snapshot(TINY_BOX, tmp_path, fetch=fake_fetch)
    return tmp_path


def test_snapshot_records_every_layer_with_a_fingerprint(snapshot):
    meta = verify_fdot_snapshot(snapshot)
    assert set(meta["files"]) == {
        "aadt_segments.json",
        "portable_sites.json",
        "telemetered_sites_tda.json",
        "telemetered_sites_non_tda.json",
    }
    assert meta["files"]["aadt_segments.json"]["features"] == 3
    assert (
        "geometry=-81.305%2C29.025%2C-81.295%2C29.035" in meta["files"]["aadt_segments.json"]["url"]
    )


def test_verify_detects_a_changed_file(snapshot):
    (snapshot / "aadt_segments.json").write_text("{}")
    with pytest.raises(ValueError, match="changed after download"):
        verify_fdot_snapshot(snapshot)


def test_server_errors_are_not_frozen(tmp_path):
    with pytest.raises(RuntimeError, match="error"):
        download_fdot_snapshot(TINY_BOX, tmp_path, fetch=lambda url: b'{"error": {"code": 400}}')


def test_each_station_uses_its_most_recent_year(snapshot):
    stations = {s.cosite: s for s in read_fdot_stations(snapshot)}
    main = stations["795008"]
    assert (main.year, main.aadt, main.aadt_flag) == (2025, 18000, "C")
    assert main.design_hour_two_way == pytest.approx(18000 * 0.09)
    assert main.site == (29.03, -81.3)
    assert main.segment == ((29.029, -81.3), (29.031, -81.3))
    assert stations["790001"].site is None


def test_haversine_one_hundredth_degree_of_latitude():
    assert haversine_m((29.0, -81.3), (29.01, -81.3)) == pytest.approx(1112, rel=0.01)
