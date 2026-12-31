"""Tests for the stress-test scenario files and their report helpers (M5)."""

from __future__ import annotations

import csv
import gzip
import xml.etree.ElementTree as ET

import pytest
import sumolib

from omniflow.config import TEST_SEEDS
from omniflow.paths import (
    DELAND_NET,
    DEMAND_DIR,
    EMERGENCY_ROUTES,
    EVENT_ROUTES,
    EVENT_SPEC,
    INCIDENT_FILE,
    LIGHT_ROUTES,
    M5_RESULTS_DIR,
    OSM_SNAPSHOT,
)
from omniflow.runner import Scenario, run_one
from omniflow.stress.report import (
    EmergencyTrip,
    emergency_delays,
    emergency_row,
    emergency_trips,
    emergency_values,
    event_split_row,
    read_emergency_csv,
    read_event_csv,
    stress_table_markdown,
    write_emergency_csv,
    write_event_csv,
)
from omniflow.stress.scenarios import (
    LIGHT_CHOICE_SEED,
    LIGHT_DEMAND_SCALE,
    campus_outline,
    choose_light_scale,
    clock_to_seconds,
    destination_weights,
    follow_road,
    inside,
    read_event_spec,
    write_emergency_routes,
    write_event_routes,
    write_incident,
    write_scaled_routes,
)

SQUARE = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0)]


def test_inside_a_ring():
    assert inside((0.5, 0.5), SQUARE)
    assert not inside((1.5, 0.5), SQUARE)
    assert not inside((0.5, -0.1), SQUARE)


def test_clock_times_map_to_simulation_seconds():
    assert clock_to_seconds("16:30") == 900  # the analysis hour starts after the warm-up
    assert clock_to_seconds("16:45") == 1800
    assert clock_to_seconds("17:30") == 4500


def test_event_spec_is_read_and_the_committed_one_is_a_flagged_placeholder(tmp_path):
    spec = read_event_spec(EVENT_SPEC)
    assert spec.is_placeholder and "PLACEHOLDER" in spec.source
    custom = tmp_path / "event.csv"
    custom.write_text("name,vehicles,begin,end,is_placeholder,source\n"
                      "game,250,17:00,17:20,false,stadium count\n")  # fmt: skip
    spec = read_event_spec(custom)
    assert (spec.vehicles, spec.begin_s, spec.end_s, spec.is_placeholder) == (
        250,
        2700,
        3900,
        False,
    )


def test_campus_outline_joins_ways_into_closed_rings(tmp_path):
    osm = tmp_path / "campus.osm.xml.gz"
    points = [(0, 0), (1, 0), (1, 1), (0, 1), (5, 5), (6, 5), (6, 6)]
    nodes = "".join(
        f'<node id="{k}" lon="{x}" lat="{y}"/>' for k, (x, y) in enumerate(points, start=1)
    )
    ways = ('<way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/></way>'
            '<way id="11"><nd ref="1"/><nd ref="4"/><nd ref="3"/></way>'  # reversed piece
            '<way id="12"><nd ref="5"/><nd ref="6"/><nd ref="7"/><nd ref="5"/></way>')  # fmt: skip
    relation = ('<relation id="99"><member type="way" ref="10" role="outer"/>'
                '<member type="way" ref="12" role="outer"/>'
                '<member type="way" ref="11" role="outer"/></relation>')  # fmt: skip
    with gzip.open(osm, "wt", encoding="utf-8") as handle:
        handle.write(f"<osm>{nodes}{ways}{relation}</osm>")
    rings = campus_outline(osm, "99")
    assert len(rings) == 2
    assert all(ring[0] == ring[-1] for ring in rings)
    assert inside((0.5, 0.5), rings[0]) and inside((5.6, 5.3), rings[1])


def test_destination_weights_add_up_the_flow_rates(tmp_path):
    routes = tmp_path / "r.rou.xml"
    routes.write_text(
        '<routes><flow id="a" period="exp(0.5)"><route edges="x y"/></flow>'
        '<flow id="b" period="exp(0.25)"><route edges="z y"/></flow>'
        '<flow id="c" period="exp(0.1)"><route edges="x w"/></flow></routes>'
    )
    assert destination_weights(routes) == {"y": 0.75, "w": 0.1}


def test_emergency_trips_read_only_emergency_vehicles(tmp_path):
    tripinfo = tmp_path / "tripinfo.xml"
    tripinfo.write_text(
        '<tripinfos><tripinfo id="a" vType="emergency" depart="5" arrival="300" timeLoss="30" '
        'departDelay="5"/>'
        '<tripinfo id="b" vType="DEFAULT_VEHTYPE" depart="0" arrival="99" timeLoss="99" '
        'departDelay="0"/>'
        '<tripinfo id="c" vType="emergency" depart="40" arrival="-1" timeLoss="10" '
        'departDelay="0"/>'
        '<tripinfo id="d" vType="emergency" depart="-1" arrival="-1" timeLoss="0" '
        'departDelay="600"/></tripinfos>'
    )
    assert emergency_delays(tripinfo) == [35.0, 10.0, 600.0]
    trips = emergency_trips(tripinfo)
    assert [(t.entered, t.finished) for t in trips] == [(True, True), (True, False), (False, False)]
    row = emergency_row("emergency", "fixed-time", 3, trips)
    assert (row["vehicles"], row["entered"], row["finished"]) == (3, 2, 1)
    assert row["mean_wait_s"] == round(605 / 3, 3) and row["mean_loss_s"] == round(40 / 3, 3)


def test_event_split_keeps_event_vehicles_apart_inside_the_cohort(tmp_path):
    # Analysis hour 900-4500 s, run ends at 5400 s.
    tripinfo = tmp_path / "tripinfo.xml"
    tripinfo.write_text(
        '<tripinfos><tripinfo id="event3.0" depart="1000" timeLoss="40" departDelay="10"/>'
        '<tripinfo id="event3.1" depart="-1" timeLoss="0" departDelay="1500"/>'
        '<tripinfo id="f7.2" depart="2000" timeLoss="300" departDelay="100"/>'
        '<tripinfo id="f7.3" depart="800" timeLoss="999" departDelay="0"/>'
        '<tripinfo id="f8.0" depart="4600" timeLoss="999" departDelay="50"/></tripinfos>'
    )
    # event3.1 never entered: scheduled at 5400 - 1500 = 3900 s, inside the hour.
    # f7.3 (800 s) and f8.0 (4550 s) are scheduled outside the hour.
    row = event_split_row(tripinfo, "fixed-time", 4)
    assert (row["event_vehicles"], row["other_vehicles"]) == (2, 1)
    assert row["event_mean_delay_s"] == (50 + 1500) / 2
    assert row["other_mean_delay_s"] == 400
    write_event_csv([row], tmp_path / "event.csv")
    assert read_event_csv(tmp_path / "event.csv") == [row]


def test_emergency_csv_round_trip(tmp_path):
    rows = [emergency_row("emergency", c, seed, [EmergencyTrip("x", True, True, seed, 10.0)])
            for c in ("b", "a") for seed in (1, 0)]  # fmt: skip
    write_emergency_csv(rows, tmp_path / "ev.csv")
    back = read_emergency_csv(tmp_path / "ev.csv")
    assert [(r["controller"], r["seed"]) for r in back] == [("a", 0), ("a", 1), ("b", 0), ("b", 1)]
    assert emergency_values(back, "emergency", "a", "mean_delay_s") == [10.0, 11.0]


def test_stress_readme_table(tmp_path):
    summary = tmp_path / "summary.csv"
    with summary.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["scenario", "controller", "metric", "mean", "ci95_low", "ci95_high",
                         "seeds"])  # fmt: skip
        writer.writerow(["peak", "fixed-time", "mean_delay_s", 100, 90, 110, 10])
        writer.writerow(["light", "fixed-time", "mean_delay_s", 50, 45, 55, 10])
        writer.writerow(["light", "fixed-time", "throughput_veh_h", 9, 8, 10, 10])
    table = stress_table_markdown(summary, ["peak", "light"], "s.csv", "x.py")
    assert "| fixed-time | 100 ± 10 | 50 ± 5 |" in table


@pytest.mark.sumo
def test_committed_scenario_files_rebuild_identically(tmp_path):
    spec = read_event_spec(EVENT_SPEC)
    built = {
        EVENT_ROUTES: write_event_routes(
            DELAND_NET, DEMAND_DIR / "peak.rou.xml", OSM_SNAPSHOT, spec, tmp_path / "event.rou.xml"
        ),
        INCIDENT_FILE: write_incident(DELAND_NET, tmp_path / "incident.add.xml"),
        EMERGENCY_ROUTES: write_emergency_routes(DELAND_NET, tmp_path / "emergency.rou.xml"),
        LIGHT_ROUTES: write_scaled_routes(
            DEMAND_DIR / "peak.rou.xml", LIGHT_DEMAND_SCALE, tmp_path / "light.rou.xml"
        ),
    }
    for committed, rebuilt in built.items():
        assert rebuilt.read_bytes() == committed.read_bytes(), committed.name


def test_emergency_route_stays_on_woodland_through_ten_signals():
    net = sumolib.net.readNet(str(DELAND_NET))
    route = follow_road(net, "128609882#0", "-1362480811#1")
    assert all("Woodland" in net.getEdge(e).getName() for e in route)
    assert sum(net.getEdge(e).getToNode().getType() == "traffic_light" for e in route) == 10


def test_scenario_options_add_extra_routes(tmp_path):
    base = Scenario("peak", tmp_path / "n.net.xml", tmp_path / "a.rou.xml", 100)
    assert base.sumo_options() == [
        f"--net-file={tmp_path / 'n.net.xml'}",
        f"--route-files={tmp_path / 'a.rou.xml'}",
    ]
    stressed = Scenario("x", tmp_path / "n.net.xml", tmp_path / "a.rou.xml", 100,
                        extra_route_files=(tmp_path / "b.rou.xml",))  # fmt: skip
    assert stressed.sumo_options()[1] == (
        f"--route-files={tmp_path / 'a.rou.xml'},{tmp_path / 'b.rou.xml'}"
    )


def test_scaled_routes_multiply_every_rate_and_flag_the_file(tmp_path):
    routes = tmp_path / "r.rou.xml"
    routes.write_text(
        '<?xml version="1.0"?>\n<!-- original header -->\n<routes>\n'
        '    <flow id="a" begin="0" end="9" period="exp(0.0001851851852)" route="x"/>\n'
        '    <flow id="b" begin="0" end="9" period="exp(0.5)" route="y"/>\n</routes>\n'
    )
    text = write_scaled_routes(routes, 0.3, tmp_path / "light.rou.xml").read_text()
    assert 'period="exp(5.555555556e-05)"' in text and 'period="exp(0.15)"' in text
    assert "HYPOTHETICAL" in text and "original header" not in text
    assert text.count("<flow ") == 2


@pytest.mark.sumo
def test_scaled_routes_thin_the_traffic_in_proportion(toy_scenario, tmp_path):
    """Unlike SUMO's --scale, which always keeps the first vehicle of every flow."""
    full = tmp_path / "full.rou.xml"
    flows = "".join(f'<flow id="f{k}" begin="0" end="3600" period="exp(0.0005)" from="W_C" '
                    'to="C_E"/>' for k in range(400))  # fmt: skip
    full.write_text(f"<routes>\n{flows}\n</routes>\n")
    light = write_scaled_routes(full, 0.3, tmp_path / "light.rou.xml")
    counts = {}
    for name, routes in (("full", full), ("light", light)):
        scenario = Scenario(name, toy_scenario.net_file, routes, 3600)
        tripinfo = run_one(scenario, NetworkDefault(), 0, tmp_path / name)[0].tripinfo
        counts[name] = sum(1 for r in ET.parse(tripinfo).getroot() if r.tag == "tripinfo")
    assert 0.24 < counts["light"] / counts["full"] < 0.36


class NetworkDefault:
    """Leaves the network's own signal program running (does nothing)."""

    name = "default"

    def additional_files(self):
        return []

    def start(self, conn):
        pass

    def step(self, conn, time_s):
        pass


def test_light_scale_is_the_largest_level_without_overload():
    def row(scale, teleports=0, not_inserted=0):
        return {"scale": scale, "teleports": teleports, "not_inserted": not_inserted}

    rows = [row(0.5, teleports=3), row(0.5), row(0.3), row(0.3, not_inserted=1), row(0.2), row(0.2)]
    assert choose_light_scale(rows) == 0.2
    assert choose_light_scale([row(0.4), row(0.2)]) == 0.4
    assert choose_light_scale([row(0.1, teleports=1)]) is None


def test_committed_light_probe_chose_the_light_scale():
    probe = M5_RESULTS_DIR / "light_demand_probe.csv"
    if not probe.exists():
        pytest.skip("run scripts/m5_choose_light_demand.py")
    with probe.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert {int(r["seed"]) for r in rows} == {LIGHT_CHOICE_SEED}  # a validation seed only
    assert LIGHT_CHOICE_SEED not in TEST_SEEDS
    assert choose_light_scale(rows) == LIGHT_DEMAND_SCALE
