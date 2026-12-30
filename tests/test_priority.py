"""Tests for the shared emergency-vehicle priority layer (M5)."""

from __future__ import annotations

import itertools

import pytest

from omniflow.control.baselines import (
    build_baseline_plans,
    make_max_pressure_controller,
    make_program_controller,
)
from omniflow.control.priority import EmergencyPriority
from omniflow.runner import Scenario, run_one
from omniflow.sumo_tools import get_connection, sumo_binary

pytestmark = pytest.mark.sumo

#: Four emergency vehicles, one per approach, spread over the run.
EMERGENCY_ROUTES = """<routes>
    <vType id="emergency" vClass="emergency" speedFactor="1.2" sigma="0" maxSpeed="20"/>
    <vehicle id="ev_ns" type="emergency" depart="150"><route edges="N_C C_S"/></vehicle>
    <vehicle id="ev_ew" type="emergency" depart="230"><route edges="E_C C_W"/></vehicle>
    <vehicle id="ev_sn" type="emergency" depart="330"><route edges="S_C C_N"/></vehicle>
    <vehicle id="ev_we" type="emergency" depart="420"><route edges="W_C C_E"/></vehicle>
</routes>
"""


@pytest.fixture(scope="module")
def toy_setup(toy_scenario, tmp_path_factory):
    out = tmp_path_factory.mktemp("priority")
    design = build_baseline_plans(toy_scenario.net_file, toy_scenario.route_file,
                                  out / "fixed.add.xml", out / "act.add.xml")  # fmt: skip
    ev_file = out / "ev.rou.xml"
    ev_file.write_text(EMERGENCY_ROUTES, encoding="utf-8")
    return design, out, ev_file


def make(kind, toy_scenario, out):
    if kind == "max-pressure":
        return make_max_pressure_controller(toy_scenario.net_file)
    file, program = ((out / "fixed.add.xml", "fixed") if kind == "fixed-time"
                     else (out / "act.add.xml", "actuated"))  # fmt: skip
    return make_program_controller(kind, file, program, toy_scenario.net_file)


def simulate(toy_scenario, ev_file, controller, seconds=700):
    """Run the toy; return emergency travel times, the light states, and the controller."""
    conn = get_connection("libsumo")
    conn.start([str(sumo_binary("sumo")), "-n", str(toy_scenario.net_file),
                "-r", f"{toy_scenario.route_file},{ev_file}", "--seed", "3",
                "--no-step-log", "true", "--no-warnings", "true",
                *[a for f in controller.additional_files() for a in ("-a", str(f))]])  # fmt: skip
    departed, travel, states, programs = {}, {}, [], []
    try:
        controller.start(conn)
        for second in range(seconds):
            controller.step(conn, float(second))
            conn.simulationStep()
            now = conn.simulation.getTime()
            for v in conn.simulation.getDepartedIDList():
                departed[v] = now
            for v in conn.simulation.getArrivedIDList():
                if v.startswith("ev_"):
                    travel[v] = now - departed[v]
            states.append(conn.trafficlight.getRedYellowGreenState("C"))
            programs.append(conn.trafficlight.getProgram("C"))
    finally:
        conn.close()
    return travel, states, programs


def check_change_intervals(states, yellow_s):
    """Every green ends in a yellow of at least yellow_s seconds; red never turns yellow."""
    for link in range(len(states[0])):
        letters = [s[link] for s in states]
        yellow_run = 0
        for before, after in itertools.pairwise(letters):
            assert not (before in "Gg" and after == "r"), f"link {link}: green straight to red"
            assert not (before == "r" and after == "y"), f"link {link}: yellow after red"
            if before == "y":
                yellow_run += 1
                if after != "y":
                    assert yellow_run >= yellow_s, f"link {link}: yellow of {yellow_run} s"
                    yellow_run = 0


@pytest.mark.parametrize("kind", ["fixed-time", "actuated", "max-pressure"])
def test_priority_speeds_up_emergency_vehicles_and_keeps_clearances(toy_setup, toy_scenario, kind):
    design, out, ev_file = toy_setup
    [timing] = design.timings.values()
    plain, _, _ = simulate(toy_scenario, ev_file, make(kind, toy_scenario, out))
    wrapped = EmergencyPriority(make(kind, toy_scenario, out), design.timings)
    fast, states, programs = simulate(toy_scenario, ev_file, wrapped)
    assert set(plain) == set(fast) == {"ev_ns", "ev_ew", "ev_sn", "ev_we"}
    assert wrapped.preemptions >= 4
    assert sum(fast.values()) < sum(plain.values())
    check_change_intervals(states, timing.yellow_s)
    if kind != "max-pressure":
        assert programs[-1] == ("fixed" if kind == "fixed-time" else "actuated")  # handed back


def test_priority_layer_does_nothing_without_emergency_vehicles(toy_setup, toy_scenario, tmp_path):
    design, out, _ = toy_setup
    scenario = Scenario("toy", toy_scenario.net_file, toy_scenario.route_file, 600)
    plain = make("max-pressure", toy_scenario, out)
    wrapped = EmergencyPriority(make("max-pressure", toy_scenario, out), design.timings)
    a, _ = run_one(scenario, plain, seed=1, out_dir=tmp_path / "a")
    b, _ = run_one(scenario, wrapped, seed=1, out_dir=tmp_path / "b")
    assert wrapped.name == "max-pressure+priority"
    assert a.tripinfo.read_text().count("<tripinfo ") == b.tripinfo.read_text().count("<tripinfo ")
    strip = lambda text: text[text.index("<tripinfo ") :]  # noqa: E731 (header names the files)
    assert strip(a.tripinfo.read_text()) == strip(b.tripinfo.read_text())
