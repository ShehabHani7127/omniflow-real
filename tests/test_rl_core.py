"""Tests for the RL agents' observations, actions and rewards (numpy only, no PyTorch)."""

from __future__ import annotations

import numpy as np
import pytest

from omniflow.control.baselines import build_signal_agents
from omniflow.control.sensing import Segment, ZoneCounter, merge_zones
from omniflow.control.signal_plan import MAX_GREEN_S, MIN_GREEN_S
from omniflow.rl.controller import PolicyController
from omniflow.rl.core import KEEP, OBS_SIZE, SWITCH
from omniflow.runner import Scenario, SignalWatch, run_one
from omniflow.sumo_tools import get_connection, sumo_binary


def test_merge_zones_counts_shared_road_once():
    a = (Segment("x_0", 50.0, 100.0, False), Segment("up_0", 30.0, 80.0, False))
    b = (Segment("y_0", 0.0, 90.0, True), Segment("up_0", 10.0, 80.0, False))
    merged = {s.lane: s for s in merge_zones([a, b])}
    assert set(merged) == {"x_0", "y_0", "up_0"}
    assert (merged["up_0"].start_m, merged["up_0"].end_m) == (10.0, 80.0)
    assert merged["y_0"].whole_lane


def green_durations(toy_scenario, policy, seconds=600):
    """Run the toy with a fixed policy; return the lengths of the green periods."""
    agents = build_signal_agents(toy_scenario.net_file)
    conn = get_connection("libsumo")
    conn.start([str(sumo_binary("sumo")), "-n", str(toy_scenario.net_file), "-r",
                str(toy_scenario.route_file), "--seed", "1", "--no-step-log", "true"])  # fmt: skip
    controller = PolicyController(agents, policy)
    observations, states = [], []
    try:
        controller.start(conn)
        for second in range(seconds):
            if second % 5 == 0:
                observations.append(agents.observe(conn, float(second)))
            controller.step(conn, float(second))
            conn.simulationStep()
            states.append(conn.trafficlight.getRedYellowGreenState("C"))
    finally:
        conn.close()
    runs = []
    for state in states:
        green = "y" not in state and any(c in "Gg" for c in state)
        if runs and runs[-1][0] == green:
            runs[-1][1] += 1
        else:
            runs.append([green, 1])
    return [n for green, n in runs[1:-1] if green], np.concatenate(observations)


@pytest.mark.sumo
def test_always_keep_runs_every_green_to_the_maximum(toy_scenario):
    greens, _ = green_durations(toy_scenario, lambda obs: np.full(len(obs), KEEP))
    assert greens and all(n == MAX_GREEN_S for n in greens)


@pytest.mark.sumo
def test_always_switch_ends_each_green_at_the_first_decision_after_the_minimum(toy_scenario):
    greens, _ = green_durations(toy_scenario, lambda obs: np.full(len(obs), SWITCH))
    assert greens and all(MIN_GREEN_S <= n < MIN_GREEN_S + 5 for n in greens)


@pytest.mark.sumo
def test_observations_have_a_fixed_size_and_stay_between_0_and_1(toy_scenario):
    _, observations = green_durations(toy_scenario, lambda obs: np.full(len(obs), SWITCH))
    assert observations.shape[1] == OBS_SIZE
    assert observations.dtype == np.float32
    assert observations.min() >= 0.0 and observations.max() <= 1.0
    assert observations[:, 0].max() > 0  # queues do appear
    assert set(np.unique(observations[:, 10])) == {0.0, 1.0}  # changes happen


@pytest.mark.sumo
def test_reward_counts_halted_vehicles_in_the_merged_zones(toy_scenario):
    agents = build_signal_agents(toy_scenario.net_file)
    conn = get_connection("libsumo")
    conn.start([str(sumo_binary("sumo")), "-n", str(toy_scenario.net_file), "-r",
                str(toy_scenario.route_file), "--seed", "1", "--no-step-log", "true"])  # fmt: skip
    try:
        agents.start(conn)
        for second in range(300):
            agents.tick(conn, float(second))
            conn.simulationStep()
        halted = agents.halted(conn)
        expected = ZoneCounter(conn).halted(agents.layouts[0].incoming_zone)
        whole_lanes = sum(conn.lane.getLastStepHaltingNumber(f"{a}_C_0") for a in "NESW")
    finally:
        conn.close()
    assert halted.shape == (1,)
    assert halted[0] == expected
    assert 0 < halted[0] <= whole_lanes  # the zone is at most the whole approach


@pytest.mark.sumo
def test_policy_controller_runs_in_the_shared_runner(toy_scenario, tmp_path):
    agents = build_signal_agents(toy_scenario.net_file)
    controller = PolicyController(agents, lambda obs: np.full(len(obs), KEEP), name="keep")
    watch = SignalWatch("C", tuple(p.green for p in agents.layouts[0].timing.phases), 0)
    scenario = Scenario("toy", toy_scenario.net_file, toy_scenario.route_file, 4500)
    files, use = run_one(scenario, controller, seed=1, out_dir=tmp_path, watches=(watch,))
    assert files.tripinfo.exists()
    timing = agents.layouts[0].timing
    cycle = len(timing.phases) * (MAX_GREEN_S + timing.yellow_s + timing.all_red_s)
    assert use.phase_changes_per_hour == pytest.approx(len(timing.phases) * 3600 / cycle, rel=0.05)
