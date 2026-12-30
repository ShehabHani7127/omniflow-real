"""Tests on the committed M2 data: FDOT snapshot, matches, templates and the peak scenario."""

from __future__ import annotations

import csv

import pytest
import sumolib

from omniflow.demand.counts import read_turning_counts
from omniflow.demand.fdot import read_fdot_stations, verify_fdot_snapshot
from omniflow.demand.locations import match_fdot_stations
from omniflow.demand.simulate import read_statistics, run_scenario
from omniflow.network.area import DELAND_STUDY_AREA
from omniflow.network.inventory import read_signal_inventory
from omniflow.paths import (
    DELAND_NET,
    DEMAND_DIR,
    FDOT_SNAPSHOT_DIR,
    M2_RESULTS_DIR,
    TURNING_MOVEMENTS_CSV,
)

pytestmark = pytest.mark.sumo


def test_committed_fdot_snapshot_is_unchanged_since_download():
    meta = verify_fdot_snapshot(FDOT_SNAPSHOT_DIR)
    assert "Florida Department of Transportation" in meta["copyright"]


def test_committed_count_locations_match_a_fresh_matching():
    net = sumolib.net.readNet(str(DELAND_NET))
    fresh, _ = match_fdot_stations(read_fdot_stations(FDOT_SNAPSHOT_DIR), net, DELAND_STUDY_AREA)
    with (M2_RESULTS_DIR / "count_locations.csv").open(encoding="utf-8") as handle:
        committed = list(csv.DictReader(handle))
    assert [(r["location_id"], r["edges"], r["holdout"]) for r in committed] == [
        (f.location_id, " ".join(f.edges), "yes" if f.holdout else "no") for f in fresh
    ]


def test_turning_movement_file_follows_the_rules():
    net = sumolib.net.readNet(str(DELAND_NET), withPrograms=True)
    counts, pending = read_turning_counts(
        TURNING_MOVEMENTS_CSV, net, read_signal_inventory(DELAND_NET)
    )
    ids = [c.location_id for c in counts] + [p.location_id for p in pending]
    assert len(ids) == len(set(ids))


def test_summary_keeps_its_design_hour_warning():
    """The placeholder/estimate banner must never be dropped (DESIGN.md 5.4)."""
    text = (M2_RESULTS_DIR / "summary.md").read_text(encoding="utf-8")
    assert "*design-hour* volumes" in text
    assert "not" in text.split("Read this first")[1][:600]


def test_peak_scenario_runs_in_sumo(tmp_path):
    files = run_scenario(DELAND_NET, DEMAND_DIR / "peak.rou.xml", tmp_path, seed=0, end=120)
    stats = read_statistics(files.statistics)
    assert stats.inserted > 50
    assert stats.collisions == 0
