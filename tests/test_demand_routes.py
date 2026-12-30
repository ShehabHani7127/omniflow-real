"""Tests for writing count targets, removing duplicate routes and writing flows."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from omniflow.demand.routes import (
    EdgeTarget,
    TurnTarget,
    unique_routes,
    write_count_files,
    write_flows,
)


def test_unique_routes_keeps_each_route_once(tmp_path):
    (tmp_path / "in.xml").write_text(
        "<routes>"
        '<vehicle id="a" depart="0"><route edges="1 2 3"/></vehicle>'
        '<vehicle id="b" depart="1"><route edges="1 2 3"/></vehicle>'
        '<vehicle id="c" depart="2"><route edges="4 5"/></vehicle>'
        "</routes>"
    )
    assert unique_routes(tmp_path / "in.xml", tmp_path / "out.xml") == 2
    routes = [r.get("edges") for r in ET.parse(tmp_path / "out.xml").getroot().iter("route")]
    assert routes == ["1 2 3", "4 5"]


def test_count_files_use_the_formats_route_sampler_reads(tmp_path):
    write_count_files(
        [EdgeTarget("e2", 30), EdgeTarget("e1", 10)],
        [TurnTarget("a", "b", 7)],
        tmp_path / "edges.xml",
        tmp_path / "turns.xml",
        begin=0,
        end=5400,
    )
    interval = ET.parse(tmp_path / "edges.xml").getroot().find("interval")
    assert (interval.get("begin"), interval.get("end")) == ("0", "5400")
    assert [(e.get("id"), e.get("entered")) for e in interval] == [("e1", "10"), ("e2", "30")]
    relation = ET.parse(tmp_path / "turns.xml").getroot().find("interval/edgeRelation")
    assert relation.attrib == {"from": "a", "to": "b", "count": "7"}


def test_flows_have_exact_rates_one_per_distinct_route(tmp_path):
    vehicles = "".join(
        f'<vehicle id="v{i}" depart="{i}"><route edges="{edges}"/></vehicle>'
        for i, edges in enumerate(["1 2", "1 2", "1 2", "3 4"])
    )
    (tmp_path / "sampled.xml").write_text(f"<routes>{vehicles}</routes>")
    summary = write_flows(
        tmp_path / "sampled.xml",
        tmp_path / "flows.rou.xml",
        begin=0,
        end=5400,
        prefix="peak",
        header="<!-- provenance -->",
    )
    assert (summary.flows, summary.expected_vehicles) == (2, 4)
    text = (tmp_path / "flows.rou.xml").read_text()
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!-- provenance -->\n')
    flows = {f.find("route").get("edges"): f for f in ET.fromstring(text).iter("flow")}
    rate = float(flows["1 2"].get("period").removeprefix("exp(").removesuffix(")"))
    assert rate * 5400 == pytest.approx(3, rel=1e-9)  # no rounding error
    assert flows["3 4"].get("departLane") == "best"
