"""Tests for the shared signal timing, Webster's method and the green wave."""

from __future__ import annotations

import pytest

from omniflow.control.signal_plan import (
    MAX_CYCLE_S,
    MIN_CYCLE_S,
    Phase,
    SignalTiming,
    all_red_state,
    all_red_time,
    critical_flow_ratios,
    design_fixed_time,
    round_up_whole,
    transition_state,
    webster_cycle,
    webster_greens,
    yellow_time,
)


def test_round_up_whole():
    assert [round_up_whole(v) for v in (3.0, 3.0000000001, 3.01, 3.5, 4.0)] == [3, 3, 4, 4, 4]


@pytest.mark.parametrize(("mph", "expected"), [(25, 3.0), (30, 4.0), (40, 4.0), (45, 5.0)])
def test_ite_yellow_time(mph, expected):
    # Y = 1.0 s + v / (2 x 3.05 m/s^2), rounded up to whole seconds, at least 3 s
    assert yellow_time(mph * 0.44704) == expected


def test_ite_all_red_time_is_clamped():
    assert all_red_time(20.0, 13.41) == 2.0  # (20 + 6.1) / 13.41 = 1.95 -> 2
    assert all_red_time(25.0, 13.41) == 3.0  # 2.32 -> 3
    assert all_red_time(1.0, 30.0) == 1.0
    assert all_red_time(80.0, 5.0) == 3.0


def test_change_states():
    assert transition_state("GGgr", "rrGG") == "yygr"  # link 3 is green in both: stays green
    assert transition_state("GGgr", "GGrr") == "GGyr"  # continuing movements stay green
    assert all_red_state("GGyr") == "GGrr"


def test_webster_textbook_example():
    # L = 10 s, Y = 0.5: C = (1.5 x 10 + 5) / (1 - 0.5) = 40 s
    assert webster_cycle(10, 0.5) == pytest.approx(40)
    assert webster_cycle(16, 0.6) == 73  # (1.5 x 16 + 5) / 0.4 = 72.5, rounded up


def test_webster_cycle_limits():
    assert webster_cycle(4, 0.05) == MIN_CYCLE_S
    assert webster_cycle(12, 0.95) == MAX_CYCLE_S  # over capacity
    assert webster_cycle(30, 0.85) == MAX_CYCLE_S  # formula above the cap


def test_greens_are_proportional_to_flow_ratios():
    assert webster_greens(100, 10, [0.3, 0.6]) == [30.0, 60.0]


def test_minimum_green_is_given_and_the_rest_redistributed():
    greens = webster_greens(60, 10, [0.01, 0.4, 0.4], min_green_s=7)
    assert greens == [7.0, 22.0, 21.0]  # 21.5 each: the spare second goes to the first


def test_greens_are_whole_seconds_that_fill_the_cycle_exactly():
    greens = webster_greens(97, 13, [0.31, 0.17, 0.22])
    assert all(g == int(g) for g in greens)
    assert sum(greens) == 97 - 13


def test_impossible_minimum_greens_are_rejected():
    with pytest.raises(ValueError):
        webster_greens(20, 10, [0.2, 0.2], min_green_s=7)


def two_phase_signal(tls_id: str) -> SignalTiming:
    # Links: 0 = lane a through, 1 = lane a left, 2 = lane b through
    return SignalTiming(
        tls_id=tls_id,
        phases=[Phase("GGr", "yyr", "rrr"), Phase("rrG", "rry", "rrr")],
        yellow_s=4.0,
        all_red_s=2.0,
        lane_of_link=["a_0", "a_0", "b_0"],
        out_lane_of_link=["n_0", "e_0", "s_0"],
    )


def test_critical_flow_ratio_counts_a_shared_lane_once_per_phase():
    timing = two_phase_signal("t")
    flows = {("a_0", "n"): 540.0, ("a_0", "e"): 180.0, ("b_0", "s"): 360.0}
    assert critical_flow_ratios(timing, flows) == pytest.approx([720 / 1800, 360 / 1800])


def test_green_wave_offsets_follow_travel_time():
    timings = {"A": two_phase_signal("A"), "B": two_phase_signal("B")}
    flows = {("a_0", "n"): 720.0, ("b_0", "s"): 360.0}
    plans = design_fixed_time(timings, flows, corridor=[("A", 0.0, 0), ("B", 25.0, 1)])
    a, b = plans["A"], plans["B"]
    assert a.cycle_s == b.cycle_s  # a shared cycle
    assert a.offset_s == 0.0
    # B's corridor phase (index 1) starts 25 s after A's phase 0
    start_of_phase_1 = b.greens_s[0] + 4.0 + 2.0
    assert b.offset_s == (25.0 - start_of_phase_1) % b.cycle_s
    assert b.offset_s == int(b.offset_s)  # whole seconds, like every other time in a plan
