"""Emergency-vehicle priority (preemption): one shared layer for every controller (M5).

When an emergency vehicle comes within ``PREEMPT_DISTANCE_M`` of a signal on
its route, the layer takes that signal over: it ends the running green with
the signal's normal yellow and all-red, shows a green that serves the
emergency vehicle's movement, holds it until the vehicle has passed, then
clears again (yellow, all-red) and hands the signal back.

The same code wraps every controller, so the comparison stays fair:

* Controllers that drive the lights from Python (max-pressure, RL) keep
  running underneath. Their commands to a signal under preemption are
  recorded but not applied; at hand-back the signal shows their latest one.
* Controllers that are SUMO programs (fixed-time, actuated) are switched back
  with ``setProgram``. A fixed-time program then resumes in step with its
  cycle (coordination survives); an actuated program restarts. If the
  program would resume inside a yellow, the layer keeps all-red one more
  second and tries again, so no movement ever sees yellow after red.

Rules: yellow and all-red are never shortened. The running green may be cut
short (minimum green is not kept during preemption). One preemption lasts at
most ``MAX_PREEMPT_S``; a signal is not taken again for the same vehicle.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from omniflow.control.controllers import Controller, ProgramController
from omniflow.control.signal_plan import (
    SignalTiming,
    all_red_state,
    is_green,
    read_signal_timings,
    transition_state,
)

#: How far ahead (metres along its route) an emergency vehicle requests green.
PREEMPT_DISTANCE_M = 300.0
#: Longest single preemption (s); afterwards the signal is handed back anyway.
MAX_PREEMPT_S = 120.0
#: SUMO vehicle class of emergency vehicles.
EMERGENCY_CLASS = "emergency"


class _SignalCommands:
    """Stands in for ``conn.trafficlight``: blocks commands to preempted signals."""

    def __init__(self, real: object, blocked: set[str], requested: dict[str, str]) -> None:
        """Wrap the real trafficlight domain."""
        self._real, self._blocked, self._requested = real, blocked, requested

    def setRedYellowGreenState(self, tls_id: str, state: str) -> None:  # noqa: N802 (SUMO's name)
        """Record the command; apply it unless the signal is preempted."""
        self._requested[tls_id] = state
        if tls_id not in self._blocked:
            self._real.setRedYellowGreenState(tls_id, state)

    def __getattr__(self, name: str) -> object:
        """Everything else goes straight to SUMO."""
        return getattr(self._real, name)


class _Connection:
    """Stands in for the SUMO connection given to the wrapped controller."""

    def __init__(self, real: ModuleType, trafficlight: _SignalCommands) -> None:
        """Wrap the real connection, replacing only the trafficlight domain."""
        self._real, self.trafficlight = real, trafficlight

    def __getattr__(self, name: str) -> object:
        """Everything else goes straight to SUMO."""
        return getattr(self._real, name)


@dataclass
class Preemption:
    """One signal taken over for one emergency vehicle.

    Attributes:
        vehicle: The emergency vehicle served.
        target: The state shown while it passes.
        stage: "yellow", "all_red", "green", "exit_yellow", "exit_all_red" or "hand_back".
        until: When the current timed stage ends (s).
        began: When the preemption began (s).
    """

    vehicle: str
    target: str
    stage: str
    until: float
    began: float


class EmergencyPriority:
    """Wrap any controller with emergency-vehicle preemption.

    Attributes:
        base: The wrapped controller.
        timings: Shared timing of every signal (phases, yellow, all-red).
        name: Controller name in the results: the base name plus "+priority".
        distance_m: Detection distance along the emergency vehicle's route.
        preemptions: How many signal takeovers happened (for reports and tests).
    """

    def __init__(
        self,
        base: Controller,
        timings: dict[str, SignalTiming],
        distance_m: float = PREEMPT_DISTANCE_M,
    ) -> None:
        """Wrap ``base``."""
        self.base, self.timings, self.distance_m = base, timings, distance_m
        self.name = f"{base.name}+priority"
        self.preemptions = 0
        self._blocked: set[str] = set()
        self._requested: dict[str, str] = {}
        self._active: dict[str, Preemption] = {}
        self._done: set[tuple[str, str]] = set()
        self._release: set[str] = set()
        self._emergency: set[str] = set()
        self._conn: _Connection | None = None

    def additional_files(self) -> list:
        """The wrapped controller's files."""
        return self.base.additional_files()

    def start(self, conn: ModuleType) -> None:
        """Start the wrapped controller behind the command filter."""
        self._conn = _Connection(conn, _SignalCommands(conn.trafficlight, self._blocked,
                                                       self._requested))  # fmt: skip
        self.base.start(self._conn)

    def step(self, conn: ModuleType, time_s: float) -> None:
        """Serve emergency vehicles first, then let the wrapped controller act.

        The order matters: the layer must decide on the state that was shown
        during the last second. If the wrapped controller acted first, a green
        it had just set could be replaced by a yellow before it was ever shown.
        """
        self._release_handed_back(conn)
        self._track_emergency_vehicles(conn)
        requests = self._requests(conn)
        for tls_id, (vehicle, link) in requests.items():
            if (
                tls_id not in self._active
                and tls_id not in self._release
                and (tls_id, vehicle) not in self._done
            ):
                self._begin(conn, tls_id, vehicle, link, time_s)
        for tls_id in list(self._active):
            self._advance(conn, tls_id, time_s, requests)
        self.base.step(self._conn, time_s)

    def _release_handed_back(self, conn: ModuleType) -> None:
        """Give signals handed back last second to the wrapped controller.

        The controller may have commanded a new state last second (after the
        hand-back state was set): show it now, one second later, so the
        hand-back state is always shown for at least one second.
        """
        for tls_id in sorted(self._release):
            self._blocked.discard(tls_id)
            wanted = self._requested.get(tls_id)
            if wanted and wanted != conn.trafficlight.getRedYellowGreenState(tls_id):
                conn.trafficlight.setRedYellowGreenState(tls_id, wanted)
        self._release.clear()

    def _track_emergency_vehicles(self, conn: ModuleType) -> None:
        for vehicle in conn.simulation.getDepartedIDList():
            if conn.vehicle.getVehicleClass(vehicle) == EMERGENCY_CLASS:
                self._emergency.add(vehicle)
        self._emergency.difference_update(conn.simulation.getArrivedIDList())

    def _requests(self, conn: ModuleType) -> dict[str, tuple[str, int]]:
        """Signal -> (emergency vehicle, link index) for every signal close ahead of one."""
        requests: dict[str, tuple[str, int]] = {}
        for vehicle in sorted(self._emergency):
            for tls_id, link, distance, _state in conn.vehicle.getNextTLS(vehicle):
                if distance > self.distance_m:
                    break
                if tls_id in self.timings and tls_id not in requests:
                    requests[tls_id] = (vehicle, link)
        return requests

    def _begin(self, conn: ModuleType, tls_id: str, vehicle: str, link: int, t: float) -> None:
        timing = self.timings[tls_id]
        current = conn.trafficlight.getRedYellowGreenState(tls_id)
        self._blocked.add(tls_id)
        self.preemptions += 1
        if is_green(current[link]) and "y" not in current:
            # The vehicle's movement is already green: hold it (this also stops a
            # SUMO program from changing the phase meanwhile).
            conn.trafficlight.setRedYellowGreenState(tls_id, current)
            self._active[tls_id] = Preemption(vehicle, current, "green", t, t)
            return
        target = next(p.green for p in timing.phases if is_green(p.green[link]))
        yellow = transition_state(current, target)
        if "y" in yellow:
            conn.trafficlight.setRedYellowGreenState(tls_id, yellow)
            self._active[tls_id] = Preemption(vehicle, target, "yellow", t + timing.yellow_s, t)
        else:  # nothing green to end (for example all-red now): clear once more
            conn.trafficlight.setRedYellowGreenState(tls_id, all_red_state(yellow))
            self._active[tls_id] = Preemption(vehicle, target, "all_red", t + timing.all_red_s, t)

    def _advance(
        self, conn: ModuleType, tls_id: str, t: float, requests: dict[str, tuple[str, int]]
    ) -> None:
        timing, p = self.timings[tls_id], self._active[tls_id]
        state = conn.trafficlight.getRedYellowGreenState(tls_id)
        if p.stage == "yellow" and t >= p.until:
            conn.trafficlight.setRedYellowGreenState(tls_id, all_red_state(state))
            p.stage, p.until = "all_red", t + timing.all_red_s
        elif p.stage == "all_red" and t >= p.until:
            conn.trafficlight.setRedYellowGreenState(tls_id, p.target)
            p.stage = "green"
        elif p.stage == "green":
            served = requests.get(tls_id, ("", 0))[0] == p.vehicle
            if not served or t - p.began >= MAX_PREEMPT_S:
                self._done.add((tls_id, p.vehicle))
                exit_yellow = "".join("y" if is_green(c) else c for c in state)
                conn.trafficlight.setRedYellowGreenState(tls_id, exit_yellow)
                p.stage, p.until = "exit_yellow", t + timing.yellow_s
        elif p.stage == "exit_yellow" and t >= p.until:
            conn.trafficlight.setRedYellowGreenState(tls_id, "r" * len(state))
            p.stage, p.until = "exit_all_red", t + timing.all_red_s
        elif p.stage == "exit_all_red" and t >= p.until:
            p.stage = "hand_back"
        if p.stage == "hand_back":
            self._hand_back(conn, tls_id, len(state))

    def _hand_back(self, conn: ModuleType, tls_id: str, n_links: int) -> None:
        """Return the signal to the wrapped controller, if it can take it now."""
        if isinstance(self.base, ProgramController):
            conn.trafficlight.setProgram(tls_id, self.base.program_id)
            if "y" in conn.trafficlight.getRedYellowGreenState(tls_id):
                conn.trafficlight.setRedYellowGreenState(tls_id, "r" * n_links)
                return  # try again next second
            self._blocked.discard(tls_id)
        else:
            wanted = self._requested.get(tls_id, "r" * n_links)
            if "y" in wanted:
                return  # the controller is in its own yellow: wait for its next state
            conn.trafficlight.setRedYellowGreenState(tls_id, wanted)
            self._release.add(tls_id)  # unblocked next second
        del self._active[tls_id]


def make_with_priority(base_factory: Callable[[], Controller], net_file: Path) -> Controller:
    """Build ``base_factory()`` wrapped in the priority layer (picklable with functools.partial)."""
    return EmergencyPriority(base_factory(), read_signal_timings(net_file))
