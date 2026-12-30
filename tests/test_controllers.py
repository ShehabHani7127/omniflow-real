"""Tests for the controllers and the runner, on the one-intersection toy network."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest

from omniflow.config import ANALYSIS_END_S
from omniflow.control.baselines import (
    build_baseline_plans,
    controller_factories,
    make_max_pressure_controller,
    make_program_controller,
)
from omniflow.control.signal_plan import (
    MIN_GREEN_S,
    read_signal_timings,
    write_fixed_time_programs,
)
from omniflow.metrics.core import compute_metrics
from omniflow.runner import Scenario, SignalWatch, run_one
from omniflow.sumo_tools import get_connection, sumo_binary

pytestmark = pytest.mark.sumo


@pytest.fixture(scope="module")
def toy_plans(toy_scenario, tmp_path_factory):
    out = tmp_path_factory.mktemp("tls")
    design = build_baseline_plans(
        toy_scenario.net_file, toy_scenario.route_file, out / "fixed.add.xml", out / "act.add.xml"
    )
    return design, out


def test_toy_plans_have_change_intervals_and_no_corridor(toy_plans):
    design, out = toy_plans
    assert design.direction == "none"
    [timing] = design.timings.values()
    assert timing.yellow_s >= 3.0
    assert timing.all_red_s >= 1.0
    text = (out / "fixed.add.xml").read_text()
    assert text.count("<phase ") == 3 * len(timing.phases)  # green, yellow, all-red each


def test_max_pressure_respects_minimum_green_and_change_intervals(toy_scenario):
    controller = make_max_pressure_controller(toy_scenario.net_file)
    [timing] = read_signal_timings(toy_scenario.net_file).values()
    conn = get_connection("libsumo")
    command = [
        str(sumo_binary("sumo")),
        "-n",
        str(toy_scenario.net_file),
        "-r",
        str(toy_scenario.route_file),
        "--seed",
        "1",
        "--no-step-log",
        "true",
    ]
    conn.start(command)
    states = []
    try:
        controller.start(conn)
        for second in range(900):
            controller.step(conn, float(second))
            conn.simulationStep()
            states.append(conn.trafficlight.getRedYellowGreenState("C"))
    finally:
        conn.close()
    runs = []  # (kind, length) of consecutive identical states
    for state in states:
        kind = "yellow" if "y" in state else ("green" if any(c in "Gg" for c in state) else "red")
        if runs and runs[-1][0] == kind:
            runs[-1][1] += 1
        else:
            runs.append([kind, 1])
    greens = [n for kind, n in runs[1:-1] if kind == "green"]
    yellows = [n for kind, n in runs[1:-1] if kind == "yellow"]
    assert greens, "max-pressure should switch phases at least once"
    assert min(greens) >= MIN_GREEN_S
    assert all(n == round(timing.yellow_s + 0.49) for n in yellows)


def test_every_controller_is_measured_on_the_same_vehicles(toy_scenario, toy_plans, tmp_path):
    _, out = toy_plans
    factories = controller_factories(
        toy_scenario.net_file, out / "fixed.add.xml", out / "act.add.xml"
    )
    scenario = Scenario("toy", toy_scenario.net_file, toy_scenario.route_file, 900)
    queue_lanes = {"N_C_0", "E_C_0", "S_C_0", "W_C_0"}
    results = {}
    for name, factory in factories.items():
        files, _ = run_one(scenario, factory(), seed=3, out_dir=tmp_path)
        results[name] = compute_metrics(
            scenario="toy", controller=name, seed=3, tripinfo=files.tripinfo,
            lanedata=files.lanedata, statistics=files.statistics, queue_lanes=queue_lanes,
            sim_end_s=900, begin_s=0, end_s=600,
        )  # fmt: skip
    cohorts = {m.cohort for m in results.values()}
    assert len(cohorts) == 1 and cohorts.pop() > 100
    assert all(m.collisions == 0 for m in results.values())
    assert all(m.mean_delay_s > 0 for m in results.values())


def first_green_starts(net_file, program_file, seconds=300):
    """Times at which phase 0 (the first green) starts, under the program in ``program_file``."""
    conn = get_connection("libsumo")
    conn.start([str(sumo_binary("sumo")), "-n", str(net_file), "-a", str(program_file),
                "--end", str(seconds), "--no-step-log", "true"])  # fmt: skip
    starts, previous = [], None
    try:
        conn.trafficlight.setProgram("C", "fixed")
        for _ in range(seconds):
            conn.simulationStep()
            phase = conn.trafficlight.getPhase("C")
            if phase == 0 and previous not in (None, 0):
                starts.append(conn.simulation.getTime())
            previous = phase
    finally:
        conn.close()
    return starts


def test_offset_delays_the_whole_cycle(toy_scenario, toy_plans, tmp_path):
    """SUMO's offset: a larger offset starts the same cycle that many seconds later.

    This is the meaning the green-wave formula offset = travel time - start
    of the corridor phase relies on.
    """
    design, _ = toy_plans
    [tls_id] = design.plans
    plan = design.plans[tls_id]
    starts = {}
    for offset in (0.0, 20.0):
        shifted = {tls_id: replace(plan, offset_s=offset)}
        program = tmp_path / f"offset{offset:g}.add.xml"
        write_fixed_time_programs(design.timings, shifted, program, "<!-- test -->")
        starts[offset] = first_green_starts(toy_scenario.net_file, program)
    assert starts[0.0] and starts[20.0]
    assert (starts[20.0][0] - starts[0.0][0]) % plan.cycle_s == pytest.approx(20.0)


def test_lane_data_queue_matches_a_per_second_count(toy_scenario, tmp_path):
    """The queue metric (lane-data waitingTime) against counting halted vehicles every second.

    They differ slightly: SUMO's lane data judges "halting" during each
    simulation step, while the per-second count looks at the vehicles on the
    lane at the end of the step. A vehicle that stops, starts or leaves the
    lane in a step can be counted by one and not the other. On the toy
    intersection the totals agree within 5%. Every controller is measured
    with the lane-data definition, so the difference does not favour anyone.
    """
    lanes = ["N_C_0", "E_C_0", "S_C_0", "W_C_0"]
    request = tmp_path / "meandata.add.xml"
    lanedata = tmp_path / "lanedata.xml"
    request.write_text(
        f'<additional><laneData id="q" file="{lanedata}" begin="0" end="600" '
        'excludeEmpty="false"/></additional>'
    )
    conn = get_connection("libsumo")
    conn.start([str(sumo_binary("sumo")), "-n", str(toy_scenario.net_file), "-r",
                str(toy_scenario.route_file), "-a", str(request), "--seed", "1",
                "--no-step-log", "true"])  # fmt: skip
    counted = dict.fromkeys(lanes, 0)
    try:
        for _ in range(600):
            conn.simulationStep()
            for lane in lanes:
                counted[lane] += conn.lane.getLastStepHaltingNumber(lane)
    finally:
        conn.close()
    lane_data = {
        lane.get("id"): float(lane.get("waitingTime"))
        for lane in ET.parse(lanedata).getroot().iter("lane")
    }
    for lane in lanes:
        assert counted[lane] > 100
        assert lane_data[lane] == pytest.approx(counted[lane], rel=0.05)


def test_signal_use_is_recorded_for_a_fixed_plan(toy_scenario, toy_plans, tmp_path):
    """A fixed plan changes phase a known number of times and gives a known green share."""
    design, out = toy_plans
    [tls_id] = design.plans
    plan, timing = design.plans[tls_id], design.timings[tls_id]
    watch = SignalWatch(tls_id, tuple(p.green for p in timing.phases), main_phase=0)
    factory = controller_factories(
        toy_scenario.net_file, out / "fixed.add.xml", out / "act.add.xml"
    )["fixed-time"]
    scenario = Scenario("toy", toy_scenario.net_file, toy_scenario.route_file, ANALYSIS_END_S)
    _, use = run_one(scenario, factory(), seed=1, out_dir=tmp_path, watches=(watch,))
    changes_per_cycle = len(timing.phases)
    assert use.phase_changes_per_hour == pytest.approx(
        changes_per_cycle * 3600 / plan.cycle_s, rel=0.02
    )
    assert use.main_green_share == pytest.approx(plan.greens_s[0] / plan.cycle_s, abs=0.01)


def interval_lengths(states: list[str]) -> set[tuple[str, int]]:
    """The (kind, seconds) of every complete yellow and all-red period in a state log."""
    lengths, previous, run = set(), states[0], 1
    for state in states[1:]:
        if state == previous:
            run += 1
            continue
        if "y" in previous:
            lengths.add(("yellow", run))
        elif not any(c in "Gg" for c in previous):
            lengths.add(("all-red", run))
        previous, run = state, 1
    return lengths


def test_sumo_programs_and_python_controllers_show_identical_change_intervals(
    toy_scenario, toy_plans
):
    # Found in M5: with half-second intervals the two kinds of controller showed
    # different yellows (SUMO programs 3 s, the Python switcher 4 s for 3.5 s).
    design, out = toy_plans
    [timing] = design.timings.values()
    expected = {("yellow", int(timing.yellow_s)), ("all-red", int(timing.all_red_s))}
    for controller in (
        make_program_controller(
            "fixed-time", out / "fixed.add.xml", "fixed", toy_scenario.net_file
        ),
        make_max_pressure_controller(toy_scenario.net_file),
    ):
        conn = get_connection("libsumo")
        conn.start([str(sumo_binary("sumo")), "-n", str(toy_scenario.net_file), "-r",
                    str(toy_scenario.route_file), "-a", str(out / "fixed.add.xml"),
                    "--no-step-log", "true"])  # fmt: skip
        states = []
        try:
            controller.start(conn)
            for second in range(900):
                controller.step(conn, float(second))
                conn.simulationStep()
                states.append(conn.trafficlight.getRedYellowGreenState("C"))
        finally:
            conn.close()
        assert interval_lengths(states) == expected, controller.name
