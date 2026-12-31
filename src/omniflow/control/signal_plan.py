"""Signal timing shared by every controller, and the fixed-time and actuated plans.

The fairness rule (DESIGN.md section 6.1): all controllers use the **same
phases** in the same order, the **same yellow and all-red times**, the same
minimum green and the same maximum green. They differ only in *when* a green
phase ends.

Sources of the numbers:

* **Phases**: the ones netconvert built for each signal (M1 network).
* **Yellow** (ITE kinematic formula): Y = t + v / (2a), with reaction time
  t = 1.0 s, comfortable deceleration a = 3.05 m/s^2 (10 ft/s^2) and v the
  highest approach speed limit. Rounded up to a whole second, at least 3 s.
* **All-red** (ITE): R = (W + L) / v, with W the width of the intersection
  and L = 6.1 m (20 ft) the length of a car. Rounded up to a whole second, 1-3 s.
* **Cycle and green splits** (Webster's method) from the calibrated demand,
  with a saturation flow of 1,800 vehicles per hour per lane.

Every duration is a **whole number of seconds**. The simulation moves in 1 s
steps, and SUMO shows a fractional program phase on a rounded-down clock
(a 3.5 s yellow followed by a 1.5 s all-red is shown as 3 s and 2 s), while
the Python controllers would show the same phases as 4 s and 1 s. Whole
seconds make every controller show exactly the designed times (M5 finding).

These are standard textbook values, to be checked against FDOT's Traffic
Engineering Manual and, ideally, the real timing sheets.
"""

from __future__ import annotations

import itertools
import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import sumolib

#: Driver reaction time used in the ITE yellow formula (s).
REACTION_TIME_S = 1.0
#: Comfortable deceleration used in the ITE yellow formula (m/s^2): 10 ft/s^2.
DECELERATION_MS2 = 3.05
#: Car length used in the ITE all-red formula (m): 20 ft.
VEHICLE_LENGTH_M = 6.1
#: Shortest green any controller may give (s).
MIN_GREEN_S = 7.0
#: Longest green the actuated, max-pressure and RL controllers may give (s).
MAX_GREEN_S = 60.0
#: Vehicles per hour one lane can discharge on green (veh/h/lane).
SATURATION_FLOW = 1800.0
#: Shortest and longest cycle a fixed-time plan may have (s).
MIN_CYCLE_S = 40.0
MAX_CYCLE_S = 150.0
#: Above this sum of critical flow ratios the intersection is treated as over
#: capacity and gets the longest cycle.
MAX_FLOW_RATIO_SUM = 0.9


def round_up_whole(value: float) -> float:
    """Round up to a whole number of seconds.

    The simulation moves in one-second steps, so a light can only show a
    whole number of seconds. With half seconds (as first built in M3), SUMO's
    own programs showed a 3.5 s yellow as 3 s (then 4 s) and our Python
    switcher as 4 s: the two kinds of controller saw different yellows, and
    SUMO's were shorter than the ITE value. Rounding up to whole seconds
    makes every controller show exactly the same intervals, never shorter
    than the formula.
    """
    return float(math.ceil(value - 1e-9))


def yellow_time(speed_ms: float) -> float:
    """ITE yellow change interval for an approach speed in m/s (whole seconds)."""
    return max(3.0, round_up_whole(REACTION_TIME_S + speed_ms / (2 * DECELERATION_MS2)))


def all_red_time(width_m: float, speed_ms: float) -> float:
    """ITE all-red clearance interval for an intersection width and speed (whole seconds)."""
    return min(3.0, max(1.0, round_up_whole((width_m + VEHICLE_LENGTH_M) / speed_ms)))


def is_green(char: str) -> bool:
    """True for SUMO's green signal letters (G: priority, g: must yield)."""
    return char in "Gg"


def all_red_state(yellow_state: str) -> str:
    """Return the all-red state that follows a yellow state.

    Every movement that was yellow turns red; movements that stay green
    through the change (for example a through movement that continues while
    a left-turn arrow ends) keep their green.
    """
    return yellow_state.replace("y", "r")


def transition_state(from_green: str, to_green: str) -> str:
    """Return the yellow state between two green states.

    A movement that is green now and red next turns yellow; every other
    movement keeps its current letter.
    """
    return "".join(
        "y" if is_green(a) and not is_green(b) else a
        for a, b in zip(from_green, to_green, strict=True)
    )


@dataclass(frozen=True)
class Phase:
    """One green phase and the change interval after it.

    Attributes:
        green: SUMO state string of the green phase.
        yellow: State string of the yellow that ends it.
        all_red: State string of the all-red after the yellow.
    """

    green: str
    yellow: str
    all_red: str


@dataclass
class SignalTiming:
    """Everything a controller needs to know about one traffic light.

    Attributes:
        tls_id: Traffic light ID in the network.
        phases: Green phases in their fixed order.
        yellow_s: Yellow time after every green (s).
        all_red_s: All-red time after every yellow (s).
        lane_of_link: Incoming lane of each signal link (by link index).
        out_lane_of_link: Outgoing lane of each signal link.
    """

    tls_id: str
    phases: list[Phase]
    yellow_s: float
    all_red_s: float
    lane_of_link: list[str] = field(default_factory=list)
    out_lane_of_link: list[str] = field(default_factory=list)

    @property
    def lost_time_s(self) -> float:
        """Time per cycle without any green: all yellows and all-reds."""
        return len(self.phases) * (self.yellow_s + self.all_red_s)


def read_signal_timings(net_file: Path) -> dict[str, SignalTiming]:
    """Read every signal's phases and compute its yellow and all-red times.

    The green phases are netconvert's, in netconvert's order. Each green is
    followed in netconvert's program by a yellow state, which is kept.
    """
    net = sumolib.net.readNet(str(net_file), withPrograms=True)
    timings = {}
    for tls in net.getTrafficLights():
        program = next(iter(tls.getPrograms().values()))
        states = [p.state for p in program.getPhases()]
        phases = []
        for i, state in enumerate(states):
            if "y" in state or not any(is_green(c) for c in state):
                continue
            following = states[(i + 1) % len(states)]
            yellow = following if "y" in following else transition_state(state, following)
            phases.append(Phase(green=state, yellow=yellow, all_red=all_red_state(yellow)))

        incoming = tls.getEdges()
        speed = max(edge.getSpeed() for edge in incoming)
        nodes = {edge.getToNode() for edge in incoming}
        points = [p for node in nodes for p in (node.getShape() or [node.getCoord()])]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        width = max(max(xs) - min(xs), max(ys) - min(ys), 5.0)

        n_links = len(states[0])
        lanes, out_lanes = [""] * n_links, [""] * n_links
        for index, links in tls.getLinks().items():
            if links:
                lanes[index] = links[0][0].getID()
                out_lanes[index] = links[0][1].getID()
        timings[tls.getID()] = SignalTiming(
            tls_id=tls.getID(),
            phases=phases,
            yellow_s=yellow_time(speed),
            all_red_s=all_red_time(width, speed),
            lane_of_link=lanes,
            out_lane_of_link=out_lanes,
        )
    return timings


# --------------------------------------------------------------------------
# Webster's method
# --------------------------------------------------------------------------


def webster_cycle(lost_time_s: float, flow_ratio_sum: float) -> float:
    """Webster's optimal cycle C = (1.5 L + 5) / (1 - Y), kept within limits.

    Args:
        lost_time_s: L, the time per cycle without green (s).
        flow_ratio_sum: Y, the sum of the critical flow ratios of all phases.

    Returns:
        The cycle length in whole seconds (rounded up), between
        ``MIN_CYCLE_S`` and ``MAX_CYCLE_S``. An intersection with Y above
        ``MAX_FLOW_RATIO_SUM`` is over capacity and gets the longest cycle.
    """
    if flow_ratio_sum >= MAX_FLOW_RATIO_SUM:
        return MAX_CYCLE_S
    cycle = (1.5 * lost_time_s + 5) / (1 - flow_ratio_sum)
    return min(MAX_CYCLE_S, max(MIN_CYCLE_S, round_up_whole(cycle)))


def webster_greens(
    cycle_s: float, lost_time_s: float, flow_ratios: list[float], min_green_s: float = MIN_GREEN_S
) -> list[float]:
    """Split the green time g_i = (C - L) y_i / Y, giving every phase at least ``min_green_s``.

    Phases that would get less than the minimum get exactly the minimum; the
    remaining green is shared by the others in proportion to their y.

    Greens are whole seconds that add up exactly to C - L (largest remainder
    rounding). The simulation steps in whole seconds, and SUMO shows a 16.8 s
    green as 16 s in every cycle (the 0.8 s always goes to the next phase),
    so fractional greens would quietly change the plan.

    Raises:
        ValueError: If the cycle cannot fit the minimum greens.
    """
    available = cycle_s - lost_time_s
    if available < min_green_s * len(flow_ratios) - 1e-9:
        raise ValueError(f"Cycle {cycle_s} s cannot fit {len(flow_ratios)} minimum greens")
    fixed: dict[int, float] = {}
    while True:
        free = [i for i in range(len(flow_ratios)) if i not in fixed]
        remaining = available - sum(fixed.values())
        weights = [max(flow_ratios[i], 1e-6) for i in free]
        total = sum(weights)
        greens = {i: remaining * w / total for i, w in zip(free, weights, strict=True)}
        short = [i for i, g in greens.items() if g < min_green_s]
        if not short:
            break
        for i in short:
            fixed[i] = min_green_s
    result = {**greens, **fixed}
    exact = [result[i] for i in range(len(flow_ratios))]
    whole = [math.floor(g + 1e-9) for g in exact]
    leftover = round(available - sum(whole))
    by_remainder = sorted(range(len(exact)), key=lambda i: (whole[i] - exact[i], i))
    for i in by_remainder[:leftover]:
        whole[i] += 1
    return [float(g) for g in whole]


def movement_lane_flows(routes_file: Path, net_file: Path) -> dict[tuple[str, str], float]:
    """Expected vehicles per hour for every (incoming lane, next edge) pair.

    Each flow's rate (from its ``exp(rate)`` period) is added to every
    edge-to-edge movement on its route. A movement's flow is shared equally
    by the lanes that serve it, so a left turn from a shared lane is counted
    on that lane, separately from the through traffic on the same lane.
    """
    net = sumolib.net.readNet(str(net_file))
    movement_flow: dict[tuple[str, str], float] = defaultdict(float)
    for flow in ET.parse(routes_file).getroot().iter("flow"):
        period = flow.get("period", "")
        if not period.startswith("exp("):
            continue
        per_hour = float(period[4:-1]) * 3600
        route = flow.find("route")
        if route is not None:
            edges = route.get("edges", "").split()
        else:  # a flow given by start and end edge: its shortest path
            path, _ = net.getShortestPath(
                net.getEdge(flow.get("from")), net.getEdge(flow.get("to"))
            )
            edges = [e.getID() for e in path or []]
        for a, b in itertools.pairwise(edges):
            movement_flow[(a, b)] += per_hour

    flows: dict[tuple[str, str], float] = defaultdict(float)
    for (a, b), per_hour in movement_flow.items():
        if not (net.hasEdge(a) and net.hasEdge(b)):
            continue
        connections = net.getEdge(a).getConnections(net.getEdge(b))
        lanes = sorted({c.getFromLane().getID() for c in connections})
        for lane in lanes:
            flows[(lane, b)] += per_hour / len(lanes)
    return dict(flows)


def _edge_of(lane_id: str) -> str:
    return lane_id.rsplit("_", 1)[0]


def critical_flow_ratios(timing: SignalTiming, flows: dict[tuple[str, str], float]) -> list[float]:
    """For each phase, the busiest lane's flow *of the movements green in that phase*.

    Divided by the saturation flow. A one-lane approach whose left turners
    get their own short arrow phase is counted fully in the through phase
    (left turners also use that green) but only with its left turners in the
    arrow phase. Counting the whole lane in both phases would make the
    intersection look over capacity when it is not.
    """
    ratios = []
    for phase in timing.phases:
        per_lane: dict[str, set[str]] = defaultdict(set)
        for i, char in enumerate(phase.green):
            if is_green(char) and timing.lane_of_link[i]:
                per_lane[timing.lane_of_link[i]].add(_edge_of(timing.out_lane_of_link[i]))
        lane_flows = [
            sum(flows.get((lane, to_edge), 0.0) for to_edge in to_edges)
            for lane, to_edges in per_lane.items()
        ]
        ratios.append(max(lane_flows, default=0.0) / SATURATION_FLOW)
    return ratios


@dataclass(frozen=True)
class FixedTimePlan:
    """A fixed-time plan for one signal.

    Attributes:
        tls_id: Traffic light ID.
        cycle_s: Cycle length (s).
        greens_s: Green time of every phase (s), in phase order.
        offset_s: When the first phase starts, modulo the cycle (s).
        flow_ratios: Critical flow ratio y of every phase.
        coordinated: True if the signal is part of the Woodland green wave.
    """

    tls_id: str
    cycle_s: float
    greens_s: tuple[float, ...]
    offset_s: float
    flow_ratios: tuple[float, ...]
    coordinated: bool

    @property
    def over_capacity(self) -> bool:
        """True if the sum of flow ratios is above the limit Webster can serve."""
        return sum(self.flow_ratios) >= MAX_FLOW_RATIO_SUM


def design_fixed_time(
    timings: dict[str, SignalTiming],
    flows: dict[tuple[str, str], float],
    corridor: list[tuple[str, float, int]],
) -> dict[str, FixedTimePlan]:
    """Design every signal's fixed-time plan; coordinate the corridor signals.

    Args:
        timings: Shared timing of every signal.
        flows: Expected vehicles per hour per lane and movement
            (``movement_lane_flows``).
        corridor: The green-wave signals in driving order, as
            ``(tls_id, travel time from the first one in s, index of the
            phase that serves the corridor's through traffic)``.

    Returns:
        One plan per signal. Corridor signals share the longest of their
        Webster cycles, and each one's corridor phase starts when a car
        leaving the first signal at the start of its green arrives.
    """
    plans: dict[str, FixedTimePlan] = {}
    ratios = {tid: critical_flow_ratios(t, flows) for tid, t in timings.items()}
    cycles = {tid: webster_cycle(t.lost_time_s, sum(ratios[tid])) for tid, t in timings.items()}
    corridor_ids = {tid for tid, _, _ in corridor}
    common = max((cycles[tid] for tid in corridor_ids), default=0.0)

    for tid, timing in timings.items():
        cycle = common if tid in corridor_ids else cycles[tid]
        cycle = max(cycle, timing.lost_time_s + MIN_GREEN_S * len(timing.phases))
        greens = webster_greens(cycle, timing.lost_time_s, ratios[tid])
        plans[tid] = FixedTimePlan(tid, round(cycle, 1), tuple(greens), 0.0, tuple(ratios[tid]),
                                   tid in corridor_ids)  # fmt: skip

    for tid, travel_s, phase_index in corridor:
        plan, timing = plans[tid], timings[tid]
        start_of_phase = sum(
            g + timing.yellow_s + timing.all_red_s for g in plan.greens_s[:phase_index]
        )
        offset = float(round(travel_s - start_of_phase) % plan.cycle_s)
        plans[tid] = FixedTimePlan(plan.tls_id, plan.cycle_s, plan.greens_s, offset,
                                   plan.flow_ratios, True)  # fmt: skip
    return plans


def _phase_elements(timing: SignalTiming, greens: list[tuple[float, float, float]]) -> str:
    """XML phases: each green (duration, minDur, maxDur), then its yellow and all-red."""
    rows = []
    for phase, (duration, min_dur, max_dur) in zip(timing.phases, greens, strict=True):
        extra = f' minDur="{min_dur:g}" maxDur="{max_dur:g}"' if min_dur != max_dur else ""
        rows.append(f'        <phase duration="{duration:g}" state="{phase.green}"{extra}/>')
        rows.append(f'        <phase duration="{timing.yellow_s:g}" state="{phase.yellow}"/>')
        rows.append(f'        <phase duration="{timing.all_red_s:g}" state="{phase.all_red}"/>')
    return "\n".join(rows)


def write_fixed_time_programs(
    timings: dict[str, SignalTiming], plans: dict[str, FixedTimePlan], out_file: Path, header: str
) -> None:
    """Write the fixed-time plans as SUMO signal programs (programID "fixed")."""
    blocks = []
    for tid in sorted(timings):
        timing, plan = timings[tid], plans[tid]
        greens = [(g, g, g) for g in plan.greens_s]
        blocks.append(
            f'    <tlLogic id="{tid}" type="static" programID="fixed" offset="{plan.offset_s:g}">\n'
            f"{_phase_elements(timing, greens)}\n"
            "    </tlLogic>"
        )
    _write_additional(out_file, header, blocks)


def write_actuated_programs(
    timings: dict[str, SignalTiming], plans: dict[str, FixedTimePlan], out_file: Path, header: str
) -> None:
    """Write gap-based actuated programs (programID "actuated").

    Every green may run from ``MIN_GREEN_S`` to ``MAX_GREEN_S``; SUMO places
    detectors on the approaches and ends a green when the gap between
    arriving vehicles exceeds 3 s (SUMO's default). The fixed-time green is
    only the starting value.
    """
    blocks = []
    for tid in sorted(timings):
        timing, plan = timings[tid], plans[tid]
        greens = [(min(max(g, MIN_GREEN_S), MAX_GREEN_S), MIN_GREEN_S, MAX_GREEN_S)
                  for g in plan.greens_s]  # fmt: skip
        blocks.append(
            f'    <tlLogic id="{tid}" type="actuated" programID="actuated" offset="0">\n'
            f"{_phase_elements(timing, greens)}\n"
            "    </tlLogic>"
        )
    _write_additional(out_file, header, blocks)


def _write_additional(out_file: Path, header: str, blocks: list[str]) -> None:
    if "--" in header.removeprefix("<!--").removesuffix("-->"):
        raise ValueError("Header text must not contain '--'")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"{header}\n<additional>\n" + "\n".join(blocks) + "\n</additional>\n",
        encoding="utf-8",
        newline="\n",
    )


#: Inventory numbers of the coordinated Woodland Blvd signals, north to south:
#: the downtown chain from Pennsylvania Ave to Voorhis Ave. Plymouth Ave (#2),
#: the north gateway with its own four-phase design, runs its own cycle.
CORRIDOR_SIGNALS = (4, 5, 6, 7, 9, 11, 14, 17, 18)


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def woodland_corridor(
    net_file: Path,
    tls_by_number: dict[int, str],
    timings: dict[str, SignalTiming],
    flows: dict[tuple[str, str], float],
) -> tuple[list[tuple[str, float, int]], str]:
    """Order the corridor signals for a green wave in Woodland's busier direction.

    Returns:
        ``([(tls_id, travel time from the first signal in s, corridor phase index)],
        direction)``, where direction is "southbound" or "northbound". The
        corridor phase is the first phase that gives priority green to the
        Woodland through movement in that direction. Travel time is the
        straight-line distance between signals at the Woodland speed limit.
    """
    net = sumolib.net.readNet(str(net_file))
    ids = [tls_by_number[n] for n in CORRIDOR_SIGNALS]

    def woodland_links(tid: str, southbound: bool) -> list[int]:
        timing = timings[tid]
        links = []
        for i, lane in enumerate(timing.lane_of_link):
            if not lane:
                continue
            edge = net.getEdge(_edge_of(lane))
            out_edge = net.getEdge(_edge_of(timing.out_lane_of_link[i]))
            if "Woodland" not in edge.getName() or "Woodland" not in out_edge.getName():
                continue
            shape = edge.getRawShape()
            heading = _bearing(shape[-2], shape[-1])
            if (90 < heading < 270) == southbound:
                links.append(i)
        return links

    totals = {}
    for southbound in (True, False):
        totals[southbound] = sum(
            flows.get((timings[tid].lane_of_link[i], _edge_of(timings[tid].out_lane_of_link[i])), 0)
            for tid in ids
            for i in woodland_links(tid, southbound)
        )
    southbound = totals[True] >= totals[False]
    order = ids if southbound else list(reversed(ids))

    corridor = []
    travel = 0.0
    previous = None
    for tid in order:
        node = next(iter({e.getToNode() for e in net.getTLS(tid).getEdges()}))
        if previous is not None:
            speed = max(e.getSpeed() for e in net.getTLS(tid).getEdges())
            travel += math.dist(previous, node.getCoord()) / speed
        previous = node.getCoord()
        links = woodland_links(tid, southbound)
        phase_index = next(
            (k for k, p in enumerate(timings[tid].phases) if any(p.green[i] == "G" for i in links)),
            0,
        )
        corridor.append((tid, round(travel, 1), phase_index))
    return corridor, "southbound" if southbound else "northbound"
