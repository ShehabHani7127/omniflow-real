"""Signal controllers behind one interface.

Every controller is driven by the same runner (``omniflow.runner``), which
starts SUMO, calls ``start`` once and ``step`` before every simulated second.
So the scenario, the seed and the simulation length cannot differ between
controllers.

* **Program controllers** (fixed-time, actuated) run a signal program that
  SUMO executes itself; ``start`` only switches every signal to that program.
* **Max-pressure** decides in Python, every few seconds, which phase gets
  green next.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Protocol

from omniflow.control.sensing import SensingZones, ZoneCounter
from omniflow.control.signal_plan import (
    MAX_GREEN_S,
    MIN_GREEN_S,
    SignalTiming,
    all_red_state,
    is_green,
    transition_state,
)


class Controller(Protocol):
    """What the runner needs from a controller."""

    name: str

    def additional_files(self) -> list[Path]:
        """SUMO input files the controller needs (for example signal programs)."""
        ...

    def start(self, conn: ModuleType) -> None:
        """Called once, right after SUMO has started."""
        ...

    def step(self, conn: ModuleType, time_s: float) -> None:
        """Called before every simulated second."""
        ...


@dataclass
class ProgramController:
    """Run one signal program (fixed-time or actuated) on every signal.

    Attributes:
        name: Controller name used in the results.
        program_file: SUMO additional file with the programs.
        program_id: The programID inside that file.
        tls_ids: The signals to switch to it.
    """

    name: str
    program_file: Path
    program_id: str
    tls_ids: list[str]

    def additional_files(self) -> list[Path]:
        """The program file."""
        return [self.program_file]

    def start(self, conn: ModuleType) -> None:
        """Switch every signal to the program."""
        for tls_id in self.tls_ids:
            conn.trafficlight.setProgram(tls_id, self.program_id)

    def step(self, conn: ModuleType, time_s: float) -> None:
        """Nothing to do: SUMO runs the program."""


@dataclass
class _SignalState:
    phase: int = 0
    green_start: float = 0.0
    next_phase: int | None = None
    all_red_at: float = 0.0
    green_at: float = 0.0


@dataclass
class MaxPressureController:
    """Max-pressure control (Varaiya 2013): green for the phase with the most pressure.

    The *pressure* of a phase is the sum, over its green movements, of the
    vehicles waiting to make the movement minus the vehicles already on the
    road it leads to. A phase whose roads are full in front and empty behind
    has high pressure. Vehicles are counted within ``SENSING_RANGE_M`` of the
    stop line (``omniflow.control.sensing``), the same range for every
    approach.

    Every ``decision_interval_s`` seconds, once the minimum green has passed,
    the phase with the highest pressure gets green (keeping the current one on
    a tie). After ``MAX_GREEN_S`` the best *other* phase must take over. Every
    change goes through yellow and all-red, with the shared times. Unlike
    fixed-time and actuated control, max-pressure may skip phases: that is how
    the method is defined.
    """

    timings: dict[str, SignalTiming]
    zones: SensingZones
    name: str = "max-pressure"
    decision_interval_s: float = 5.0
    _states: dict[str, _SignalState] = field(default_factory=dict)

    def additional_files(self) -> list[Path]:
        """No extra files: decisions are made in Python."""
        return []

    def start(self, conn: ModuleType) -> None:
        """Give every signal its first phase."""
        for tls_id, timing in self.timings.items():
            self._states[tls_id] = _SignalState()
            conn.trafficlight.setRedYellowGreenState(tls_id, timing.phases[0].green)

    def pressures(self, conn: ModuleType, timing: SignalTiming) -> list[float]:
        """Pressure of every phase of one signal."""
        counter = ZoneCounter(conn)
        incoming: dict[str, int] = {}
        outgoing: dict[str, int] = {}

        def waiting(lane: str) -> int:
            if lane not in incoming:
                incoming[lane] = counter.count(self.zones.upstream[lane])
            return incoming[lane]

        def ahead(lane: str) -> int:
            if lane not in outgoing:
                outgoing[lane] = counter.count(self.zones.downstream[lane])
            return outgoing[lane]

        result = []
        for phase in timing.phases:
            movements = {
                (timing.lane_of_link[i], timing.out_lane_of_link[i])
                for i, c in enumerate(phase.green)
                if is_green(c) and timing.lane_of_link[i]
            }
            result.append(float(sum(waiting(a) - ahead(b) for a, b in movements)))
        return result

    def step(self, conn: ModuleType, time_s: float) -> None:
        """Advance changes in progress and make due decisions."""
        for tls_id, timing in self.timings.items():
            state = self._states[tls_id]
            if state.next_phase is not None:
                if time_s >= state.green_at:
                    state.phase, state.next_phase = state.next_phase, None
                    state.green_start = time_s
                    conn.trafficlight.setRedYellowGreenState(
                        tls_id, timing.phases[state.phase].green
                    )
                elif time_s >= state.all_red_at:
                    current = timing.phases[state.phase].green
                    target = timing.phases[state.next_phase].green
                    conn.trafficlight.setRedYellowGreenState(
                        tls_id, all_red_state(transition_state(current, target))
                    )
                continue

            elapsed = time_s - state.green_start
            must_change = elapsed >= MAX_GREEN_S
            due = (
                elapsed >= MIN_GREEN_S
                and round(elapsed - MIN_GREEN_S) % round(self.decision_interval_s) == 0
            )
            if not (must_change or due):
                continue
            pressure = self.pressures(conn, timing)
            candidates = [
                k for k in range(len(timing.phases)) if not (must_change and k == state.phase)
            ]
            best = max(candidates, key=lambda k: (pressure[k], k == state.phase, -k))
            if best == state.phase:
                continue
            current = timing.phases[state.phase].green
            conn.trafficlight.setRedYellowGreenState(
                tls_id, transition_state(current, timing.phases[best].green)
            )
            state.next_phase = best
            state.all_red_at = time_s + timing.yellow_s
            state.green_at = time_s + timing.yellow_s + timing.all_red_s
