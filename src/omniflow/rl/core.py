"""The RL agents' view of the network and their effect on it (DESIGN.md section 7).

One agent per signal; all agents share one policy, so every agent must see
numbers of the same size and meaning and choose from the same actions:

* **Action** (every ``DECISION_INTERVAL_S`` seconds): 0 = keep the current
  green, 1 = switch to the next phase in the fixed order. A switch is ignored
  before the minimum green; the maximum green forces one. Changes run through
  the shared ``SignalSwitcher`` (the same yellow and all-red as max-pressure).
* **Observation** (``OBS_SIZE`` numbers between 0 and 1), described relative
  to the current phase so it means the same at every intersection:

  ===  ==========================================================
  0-1  current phase: longest queue, average density
  2-3  next phase: the same
  4-5  all other phases together: the same (0 if there are none)
  6    how full the roads are that the current phase feeds
  7    the same for the next phase
  8    green time so far, as a share of the maximum green
  9    1 if the minimum green has passed
  10   1 while a change (yellow or all-red) is in progress
  ===  ==========================================================

  Queues and densities are measured in the same sensing zones as
  max-pressure (100 m from the stop line), divided by how many cars fit.
* **Reward**: minus the number of halted vehicles in the agent's incoming
  zones, added up every second of the step and divided by ``REWARD_SCALE``.
  Over an episode this adds up to minus the stopped time of all vehicles near
  the signal, the quantity the delay metric is about.

This module needs only numpy, so the same code runs in training (``env.py``)
and in evaluation (``controller.py``) and is tested without PyTorch.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType

import numpy as np

from omniflow.control.controllers import SignalSwitcher
from omniflow.control.sensing import (
    Segment,
    SensingZones,
    ZoneCounter,
    merge_zones,
    zone_length,
)
from omniflow.control.signal_plan import MAX_GREEN_S, MIN_GREEN_S, SignalTiming, is_green

#: Seconds between two decisions of an agent.
DECISION_INTERVAL_S = 5
#: Length of the observation vector.
OBS_SIZE = 11
#: Road length one queued car occupies (m): about 5 m of car plus 2.5 m gap.
VEHICLE_SPACE_M = 7.5
#: Vehicle-seconds of halting per unit of reward. Chosen so that a step's
#: reward is about -0.1 to -0.3 and the value of a state about -10 to -30:
#: much larger values would let the value function's gradient dominate
#: PPO's gradient clipping and slow the policy's learning.
REWARD_SCALE = 1000.0
KEEP, SWITCH = 0, 1


@dataclass(frozen=True)
class AgentLayout:
    """Which lanes and zones belong to one agent's phases.

    Attributes:
        tls_id: Traffic light ID.
        timing: The signal's shared timing.
        phase_in: Incoming lanes with green, per phase.
        phase_out: Outgoing lanes those greens lead to, per phase.
        incoming_zone: All incoming zones merged (for the reward).
    """

    tls_id: str
    timing: SignalTiming
    phase_in: tuple[tuple[str, ...], ...]
    phase_out: tuple[tuple[str, ...], ...]
    incoming_zone: tuple[Segment, ...]


def build_layouts(timings: dict[str, SignalTiming], zones: SensingZones) -> list[AgentLayout]:
    """One layout per signal, sorted by traffic light ID (the agent order)."""
    layouts = []
    for tls_id in sorted(timings):
        timing = timings[tls_id]
        phase_in, phase_out = [], []
        for phase in timing.phases:
            links = [i for i, c in enumerate(phase.green) if is_green(c) and timing.lane_of_link[i]]
            phase_in.append(tuple(sorted({timing.lane_of_link[i] for i in links})))
            phase_out.append(tuple(sorted({timing.out_lane_of_link[i] for i in links})))
        incoming = sorted({lane for lane in timing.lane_of_link if lane})
        layouts.append(
            AgentLayout(
                tls_id=tls_id,
                timing=timing,
                phase_in=tuple(phase_in),
                phase_out=tuple(phase_out),
                incoming_zone=merge_zones([zones.upstream[lane] for lane in incoming]),
            )
        )
    return layouts


class SignalAgents:
    """All RL agents of one simulation: observations, actions, rewards."""

    def __init__(self, timings: dict[str, SignalTiming], zones: SensingZones) -> None:
        """Prepare the agents for the signals in ``timings``."""
        self.zones = zones
        self.layouts = build_layouts(timings, zones)
        self.agent_ids = [layout.tls_id for layout in self.layouts]
        self.switchers: list[SignalSwitcher] = []
        self._capacity: dict[tuple[str, str], float] = {}
        for direction, table in (("up", zones.upstream), ("down", zones.downstream)):
            for lane, zone in table.items():
                self._capacity[(direction, lane)] = max(1.0, zone_length(zone) / VEHICLE_SPACE_M)

    @property
    def n_agents(self) -> int:
        """Number of agents (signals)."""
        return len(self.layouts)

    def start(self, conn: ModuleType, time_s: float = 0.0) -> None:
        """Give every signal its first phase."""
        self.switchers = [SignalSwitcher(layout.tls_id, layout.timing) for layout in self.layouts]
        for switcher in self.switchers:
            switcher.start(conn, time_s)

    def apply(self, conn: ModuleType, time_s: float, actions: np.ndarray) -> None:
        """Carry out the agents' keep/switch decisions."""
        for switcher, action in zip(self.switchers, actions, strict=True):
            if (
                int(action) == SWITCH
                and switcher.in_green
                and switcher.elapsed(time_s) >= MIN_GREEN_S
            ):
                switcher.change_to(conn, time_s, self._next(switcher))

    def tick(self, conn: ModuleType, time_s: float) -> None:
        """Advance changes in progress and enforce the maximum green (every second)."""
        for switcher in self.switchers:
            if not switcher.in_green:
                switcher.tick(conn, time_s)
            elif switcher.elapsed(time_s) >= MAX_GREEN_S:
                switcher.change_to(conn, time_s, self._next(switcher))

    @staticmethod
    def _next(switcher: SignalSwitcher) -> int:
        return (switcher.phase + 1) % len(switcher.timing.phases)

    def halted(self, conn: ModuleType, counter: ZoneCounter | None = None) -> np.ndarray:
        """Halted vehicles in every agent's incoming zones."""
        counter = counter or ZoneCounter(conn)
        return np.array(
            [counter.halted(layout.incoming_zone) for layout in self.layouts], dtype=np.float64
        )

    def observe(self, conn: ModuleType, time_s: float) -> np.ndarray:
        """The observation of every agent, shape (n_agents, OBS_SIZE)."""
        counter = ZoneCounter(conn)
        rows = [
            self._observe_one(counter, layout, switcher, time_s)
            for layout, switcher in zip(self.layouts, self.switchers, strict=True)
        ]
        return np.asarray(rows, dtype=np.float32)

    def _queue_density(self, counter: ZoneCounter, lanes: tuple[str, ...]) -> tuple[float, float]:
        if not lanes:
            return 0.0, 0.0
        queues, densities = [], []
        for lane in lanes:
            zone, capacity = self.zones.upstream[lane], self._capacity[("up", lane)]
            queues.append(counter.halted(zone) / capacity)
            densities.append(counter.count(zone) / capacity)
        return min(1.0, max(queues)), min(1.0, sum(densities) / len(densities))

    def _downstream(self, counter: ZoneCounter, lanes: tuple[str, ...]) -> float:
        if not lanes:
            return 0.0
        shares = [
            counter.count(self.zones.downstream[lane]) / self._capacity[("down", lane)]
            for lane in lanes
        ]
        return min(1.0, sum(shares) / len(shares))

    def _observe_one(
        self, counter: ZoneCounter, layout: AgentLayout, switcher: SignalSwitcher, time_s: float
    ) -> list[float]:
        n = len(layout.phase_in)
        current = switcher.phase if switcher.in_green else switcher.next_phase
        upcoming = (current + 1) % n
        others = tuple(sorted({lane for k in range(n) if k not in (current, upcoming)
                               for lane in layout.phase_in[k]}))  # fmt: skip
        in_green = switcher.in_green
        elapsed = switcher.elapsed(time_s) if in_green else 0.0
        return [
            *self._queue_density(counter, layout.phase_in[current]),
            *self._queue_density(counter, layout.phase_in[upcoming] if n > 1 else ()),
            *self._queue_density(counter, others),
            self._downstream(counter, layout.phase_out[current]),
            self._downstream(counter, layout.phase_out[upcoming] if n > 1 else ()),
            min(1.0, elapsed / MAX_GREEN_S),
            1.0 if in_green and elapsed >= MIN_GREEN_S else 0.0,
            0.0 if in_green else 1.0,
        ]
