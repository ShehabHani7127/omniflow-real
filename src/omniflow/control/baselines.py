"""The three baseline controllers of milestone M3, and how their plans are made.

* **fixed-time**: Webster cycle and splits from the calibrated demand; the
  downtown Woodland signals share one cycle with green-wave offsets.
* **actuated**: the same phases, each green between the minimum and maximum
  green, extended while vehicles keep arriving (SUMO's gap-based logic).
* **max-pressure**: green for the phase with the most queued vehicles in front
  and the most space behind.

None of them is tuned on the test seeds: the fixed-time plan comes from a
formula and the demand file; actuated and max-pressure use standard settings.
"""

from __future__ import annotations

import csv
import functools
from dataclasses import dataclass
from pathlib import Path

import sumolib

from omniflow.control.controllers import Controller, MaxPressureController, ProgramController
from omniflow.control.sensing import build_sensing_zones
from omniflow.control.signal_plan import (
    CORRIDOR_SIGNALS,
    FixedTimePlan,
    SignalTiming,
    design_fixed_time,
    movement_lane_flows,
    read_signal_timings,
    woodland_corridor,
    write_actuated_programs,
    write_fixed_time_programs,
)
from omniflow.network.inventory import read_signal_inventory
from omniflow.rl.core import SignalAgents
from omniflow.runner import ControllerFactory, SignalWatch
from omniflow.sumo_tools import sumo_version

CONTROLLER_NAMES = ("fixed-time", "actuated", "max-pressure")


@dataclass(frozen=True)
class BaselineDesign:
    """The designed plans and how they were made."""

    timings: dict[str, SignalTiming]
    plans: dict[str, FixedTimePlan]
    corridor: list[tuple[str, float, int]]
    direction: str


def _header(kind: str, routes_file: Path, direction: str) -> str:
    lines = [
        f"{kind} signal programs, built by scripts/run_baselines.py",
        f"(Eclipse SUMO {sumo_version()}). Do not edit by hand: rebuild them.",
        f"Demand: {routes_file.name}. Green wave on Woodland Blvd: {direction}.",
        "Yellow and all-red: ITE formulas; cycle and splits: Webster; see",
        "src/omniflow/control/signal_plan.py for every number's source.",
    ]
    return "<!--\n" + "\n".join(f"    {line}" for line in lines) + "\n-->"


def _has_geo_reference(net_file: Path) -> bool:
    """True if the network knows where it lies on Earth (OSM-built networks do)."""
    return sumolib.net.readNet(str(net_file)).hasGeoProj()


def build_baseline_plans(
    net_file: Path, routes_file: Path, fixed_file: Path, actuated_file: Path
) -> BaselineDesign:
    """Design the fixed-time plans and write the fixed-time and actuated programs."""
    timings = read_signal_timings(net_file)
    flows = movement_lane_flows(routes_file, net_file)
    if _has_geo_reference(net_file):
        by_number = {s.signal_no: s.tls_id for s in read_signal_inventory(net_file)}
    else:  # a hand-made network without geo-coordinates (for example in tests)
        by_number = {}
    if by_number and all(n in by_number for n in CORRIDOR_SIGNALS):
        corridor, direction = woodland_corridor(net_file, by_number, timings, flows)
    else:  # a network without the Woodland corridor
        corridor, direction = [], "none"
    plans = design_fixed_time(timings, flows, corridor)
    write_fixed_time_programs(
        timings, plans, fixed_file, _header("Fixed-time", routes_file, direction)
    )
    write_actuated_programs(
        timings, plans, actuated_file, _header("Actuated", routes_file, direction)
    )
    return BaselineDesign(timings=timings, plans=plans, corridor=corridor, direction=direction)


def write_plans_csv(design: BaselineDesign, net_file: Path, csv_file: Path) -> None:
    """Write every signal's plan (cycle, greens, offset, flow ratios) as a table."""
    names = {s.tls_id: (s.signal_no, s.name) for s in read_signal_inventory(net_file)}
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["signal_no", "name", "tls_id", "phases", "cycle_s", "greens_s", "yellow_s",
             "all_red_s", "offset_s", "flow_ratios", "flow_ratio_sum", "coordinated"]
        )  # fmt: skip
        for tid in sorted(design.plans, key=lambda t: names[t][0]):
            plan, timing = design.plans[tid], design.timings[tid]
            writer.writerow(
                [names[tid][0], names[tid][1], tid, len(timing.phases), plan.cycle_s,
                 " ".join(f"{g:g}" for g in plan.greens_s), timing.yellow_s, timing.all_red_s,
                 plan.offset_s, " ".join(f"{y:.3f}" for y in plan.flow_ratios),
                 round(sum(plan.flow_ratios), 3), "yes" if plan.coordinated else "no"]
            )  # fmt: skip


def make_program_controller(
    name: str, program_file: Path, program_id: str, net_file: Path
) -> Controller:
    """Build a controller that runs one SUMO program on every signal."""
    return ProgramController(name, program_file, program_id, sorted(read_signal_timings(net_file)))


def make_max_pressure_controller(net_file: Path) -> Controller:
    """Build a max-pressure controller for every signal of the network."""
    timings = read_signal_timings(net_file)
    incoming = {lane for t in timings.values() for lane in t.lane_of_link if lane}
    outgoing = {lane for t in timings.values() for lane in t.out_lane_of_link if lane}
    return MaxPressureController(timings, build_sensing_zones(net_file, incoming, outgoing))


def build_signal_agents(net_file: Path) -> SignalAgents:
    """The RL agents of a network: shared timing and the same 100 m sensing zones."""
    timings = read_signal_timings(net_file)
    incoming = {lane for t in timings.values() for lane in t.lane_of_link if lane}
    outgoing = {lane for t in timings.values() for lane in t.out_lane_of_link if lane}
    return SignalAgents(timings, build_sensing_zones(net_file, incoming, outgoing))


def controller_factories(
    net_file: Path, fixed_file: Path, actuated_file: Path
) -> dict[str, ControllerFactory]:
    """Factories for the three baselines (picklable, for worker processes)."""
    return {
        "fixed-time": functools.partial(
            make_program_controller, "fixed-time", fixed_file, "fixed", net_file
        ),
        "actuated": functools.partial(
            make_program_controller, "actuated", actuated_file, "actuated", net_file
        ),
        "max-pressure": functools.partial(make_max_pressure_controller, net_file),
    }


def signal_watches(design: BaselineDesign) -> tuple[SignalWatch, ...]:
    """Every signal, with its corridor phase if it is on the Woodland green wave."""
    main = {tid: phase for tid, _, phase in design.corridor}
    return tuple(
        SignalWatch(tid, tuple(p.green for p in timing.phases), main.get(tid))
        for tid, timing in sorted(design.timings.items())
    )


def queue_lanes(timings: dict[str, SignalTiming]) -> tuple[str, ...]:
    """Every lane that leads into a signal (where queues are measured)."""
    return tuple(sorted({lane for t in timings.values() for lane in t.lane_of_link if lane}))
