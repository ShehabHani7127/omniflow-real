"""Performance metrics of one run, computed only from SUMO's output files.

Definitions (DESIGN.md section 8):

* **Cohort**: every vehicle *scheduled* to depart in the analysis hour. The
  schedule comes from the demand, not from the controller, so every
  controller is measured on the same vehicles.
* **Delay** of a cohort vehicle: time lost against free driving (timeLoss)
  plus time spent waiting to enter the network (departDelay). A vehicle that
  never entered counts with the time it waited until the end; one still
  driving at the end counts with its delay so far. Both are lower bounds, so
  the share of such vehicles is reported next to the delay.
* **Queue**: vehicles standing still on the lanes leading into signals,
  averaged over the analysis hour and over those lanes (SUMO's lane data:
  total standing time divided by the length of the hour).
* **Throughput**: vehicles that finished their trip during the analysis
  hour, per hour.
* **CO2**: grams emitted by the cohort per cohort vehicle (SUMO's HBEFA4
  model of a European petrol car: use it to compare controllers only).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from omniflow.config import ANALYSIS_BEGIN_S, ANALYSIS_END_S


@dataclass(frozen=True)
class RunMetrics:
    """Every number reported for one run."""

    scenario: str
    controller: str
    seed: int
    cohort: int
    finished: int
    unfinished: int
    not_inserted: int
    mean_delay_s: float
    mean_queue_veh: float
    throughput_veh_h: float
    co2_g_per_veh: float
    teleports: int
    collisions: int
    emergency_braking: int
    phase_changes_per_hour: float = 0.0
    main_green_share: float = 0.0

    @property
    def incomplete_share(self) -> float:
        """Share of the cohort that never entered or had not finished at the end."""
        return (self.unfinished + self.not_inserted) / self.cohort if self.cohort else 0.0


def scheduled_departure(trip: ET.Element, sim_end_s: float) -> float:
    """When a vehicle was supposed to depart, from its tripinfo record.

    For a vehicle that entered: actual departure minus the waiting time. For
    one that never entered (depart = -1): its waiting time counts until the
    end of the run, so the schedule is the end minus that wait.
    """
    depart = float(trip.get("depart", "-1"))
    wait = float(trip.get("departDelay", "0"))
    return (depart if depart >= 0 else sim_end_s) - wait


def compute_metrics(
    *,
    scenario: str,
    controller: str,
    seed: int,
    tripinfo: Path,
    lanedata: Path,
    statistics: Path,
    queue_lanes: set[str],
    sim_end_s: float,
    begin_s: float = ANALYSIS_BEGIN_S,
    end_s: float = ANALYSIS_END_S,
    phase_changes_per_hour: float = 0.0,
    main_green_share: float = 0.0,
) -> RunMetrics:
    """Compute the metrics of one run from its output files.

    The last two arguments describe how the controller used green time; the
    runner records them while the simulation runs and passes them through.
    """
    hours = (end_s - begin_s) / 3600
    cohort = finished = unfinished = not_inserted = 0
    delay_sum = co2_mg = 0.0
    throughput = 0
    for _, trip in ET.iterparse(tripinfo, events=("end",)):
        if trip.tag != "tripinfo":
            continue
        arrival = float(trip.get("arrival", "-1"))
        if begin_s <= arrival < end_s:
            throughput += 1
        if begin_s <= scheduled_departure(trip, sim_end_s) < end_s:
            cohort += 1
            delay_sum += float(trip.get("timeLoss", "0")) + float(trip.get("departDelay", "0"))
            emissions = trip.find("emissions")
            if emissions is not None:
                co2_mg += float(emissions.get("CO2_abs", "0"))
            if float(trip.get("depart", "-1")) < 0:
                not_inserted += 1
            elif arrival < 0:
                unfinished += 1
            else:
                finished += 1
        trip.clear()

    waiting = []
    for lane in ET.parse(lanedata).getroot().iter("lane"):
        if lane.get("id") in queue_lanes:
            waiting.append(float(lane.get("waitingTime", "0")) / (end_s - begin_s))

    root = ET.parse(statistics).getroot()
    teleports = root.find("teleports")
    safety = root.find("safety")
    return RunMetrics(
        scenario=scenario,
        controller=controller,
        seed=seed,
        cohort=cohort,
        finished=finished,
        unfinished=unfinished,
        not_inserted=not_inserted,
        mean_delay_s=round(delay_sum / cohort, 2) if cohort else 0.0,
        mean_queue_veh=round(sum(waiting) / len(waiting), 3) if waiting else 0.0,
        throughput_veh_h=round(throughput / hours, 1),
        co2_g_per_veh=round(co2_mg / 1000 / cohort, 2) if cohort else 0.0,
        teleports=int(teleports.get("total", 0)) if teleports is not None else 0,
        collisions=int(safety.get("collisions", 0)) if safety is not None else 0,
        emergency_braking=int(safety.get("emergencyBraking", 0)) if safety is not None else 0,
        phase_changes_per_hour=phase_changes_per_hour,
        main_green_share=main_green_share,
    )
