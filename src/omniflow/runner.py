"""Run one simulation: one scenario, one controller, one seed.

This is the only code that starts SUMO for an experiment (DESIGN.md
principle 2). Every controller goes through it, so they all get the same
network, the same traffic file, the same seed, the same simulation length and
the same output files, and the metrics are computed the same way for all.

Runs are independent, so several run in parallel, each in its own process:
``libsumo`` holds one simulation per process.
"""

from __future__ import annotations

import multiprocessing
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from omniflow.config import ANALYSIS_BEGIN_S, ANALYSIS_END_S
from omniflow.control.controllers import Controller
from omniflow.metrics.core import RunMetrics, compute_metrics
from omniflow.sumo_tools import get_connection, sumo_binary


@dataclass(frozen=True)
class Scenario:
    """A traffic situation to test controllers on.

    Attributes:
        name: Short name used in results, for example "peak".
        net_file: The SUMO network.
        routes_file: The traffic demand.
        end_s: Simulated seconds.
        description: One line for reports.
        extra_route_files: More demand on top of ``routes_file`` (M5: event
            trips, emergency vehicles).
        additional_files: Disturbances as SUMO additional files (M5: a road
            closure). They belong to the scenario, never to a controller, so
            every controller faces exactly the same disturbance.

    There is deliberately no demand-scale option: SUMO's ``--scale`` always
    keeps the first vehicle of every flow, so on the DeLand demand it does
    not thin traffic in proportion. Lighter demand is a route file with
    smaller flow rates (``omniflow.stress.scenarios.write_scaled_routes``).
    """

    name: str
    net_file: Path
    routes_file: Path
    end_s: int
    description: str = ""
    extra_route_files: tuple[Path, ...] = ()
    additional_files: tuple[Path, ...] = ()

    def sumo_options(self) -> list[str]:
        """The SUMO options that load this scenario's demand and disturbances."""
        routes = ",".join(str(p) for p in (self.routes_file, *self.extra_route_files))
        options = [f"--net-file={self.net_file}", f"--route-files={routes}"]
        return options


@dataclass(frozen=True)
class RunFiles:
    """Output files of one run."""

    tripinfo: Path
    lanedata: Path
    statistics: Path
    warnings: Path


@dataclass(frozen=True)
class SignalWatch:
    """A signal whose use of green time the runner records.

    Attributes:
        tls_id: Traffic light ID.
        greens: The green state string of each phase, in phase order.
        main_phase: Index of the phase that serves the main road (the
            Woodland through traffic), or None if the signal is not on the
            corridor.
    """

    tls_id: str
    greens: tuple[str, ...]
    main_phase: int | None = None


@dataclass
class SignalUse:
    """How the controller used green time during the analysis hour.

    Attributes:
        phase_changes_per_hour: Changes of phase per signal and hour (each
            change costs one yellow and one all-red).
        main_green_share: Share of the hour the main-road phase was green,
            averaged over the corridor signals (0 if there are none).
    """

    phase_changes_per_hour: float = 0.0
    main_green_share: float = 0.0


class _SignalRecorder:
    """Counts phase changes and seconds of green per phase, once per second."""

    def __init__(self, watches: tuple[SignalWatch, ...]) -> None:
        self.watches = watches
        self.previous: dict[str, str] = {}
        self.changes = 0
        self.main_seconds: dict[str, int] = {
            w.tls_id: 0 for w in watches if w.main_phase is not None
        }
        self.seconds = 0

    def record(self, conn: ModuleType) -> None:
        self.seconds += 1
        for watch in self.watches:
            state = conn.trafficlight.getRedYellowGreenState(watch.tls_id)
            previous = self.previous.get(watch.tls_id, state)
            if "y" in state and "y" not in previous:
                self.changes += 1
            if watch.main_phase is not None and state == watch.greens[watch.main_phase]:
                self.main_seconds[watch.tls_id] += 1
            self.previous[watch.tls_id] = state

    def result(self) -> SignalUse:
        if not self.watches or not self.seconds:
            return SignalUse()
        hours = self.seconds / 3600
        shares = [n / self.seconds for n in self.main_seconds.values()]
        return SignalUse(
            phase_changes_per_hour=round(self.changes / len(self.watches) / hours, 1),
            main_green_share=round(sum(shares) / len(shares), 4) if shares else 0.0,
        )


def _meandata_file(out_dir: Path, tag: str) -> tuple[Path, Path]:
    """Write the lane-data request (queues in the analysis hour) and return both paths."""
    lanedata = out_dir / f"lanedata_{tag}.xml"
    request = out_dir / f"meandata_{tag}.add.xml"
    request.write_text(
        "<additional>\n"
        f'    <laneData id="analysis" file="{lanedata.name}" begin="{ANALYSIS_BEGIN_S}" '
        f'end="{ANALYSIS_END_S}" excludeEmpty="false"/>\n'
        "</additional>\n",
        encoding="utf-8",
        newline="\n",
    )
    return request, lanedata


def run_one(
    scenario: Scenario,
    controller: Controller,
    seed: int,
    out_dir: Path,
    watches: tuple[SignalWatch, ...] = (),
) -> tuple[RunFiles, SignalUse]:
    """Simulate ``scenario`` once under ``controller`` with ``seed``.

    Returns:
        The output files, and how the watched signals used green time
        during the analysis hour.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{scenario.name}_{controller.name}_seed{seed}"
    meandata, lanedata = _meandata_file(out_dir, tag)
    files = RunFiles(
        tripinfo=out_dir / f"tripinfo_{tag}.xml",
        lanedata=lanedata,
        statistics=out_dir / f"statistics_{tag}.xml",
        warnings=out_dir / f"warnings_{tag}.txt",
    )
    additional = ",".join(
        str(p) for p in [*controller.additional_files(), *scenario.additional_files, meandata]
    )
    conn = get_connection("libsumo")
    conn.start(
        [
            str(sumo_binary("sumo")),
            *scenario.sumo_options(),
            f"--additional-files={additional}",
            f"--seed={seed}",
            f"--end={scenario.end_s}",
            "--no-step-log=true",
            # Warnings (mostly teleports) would flood the console; their totals
            # are in the statistics file. Errors still go to the log.
            "--no-warnings=true",
            f"--error-log={files.warnings}",
            f"--tripinfo-output={files.tripinfo}",
            "--tripinfo-output.write-unfinished=true",
            "--tripinfo-output.write-undeparted=true",
            "--device.emissions.probability=1",
            f"--statistic-output={files.statistics}",
        ]
    )
    recorder = _SignalRecorder(watches)
    try:
        controller.start(conn)
        for second in range(scenario.end_s):
            controller.step(conn, float(second))
            conn.simulationStep()
            if ANALYSIS_BEGIN_S < second + 1 <= ANALYSIS_END_S:
                recorder.record(conn)
    finally:
        conn.close()
    return files, recorder.result()


#: Builds a controller inside a worker process (controllers hold live state,
#: so each run gets a fresh one).
ControllerFactory = Callable[[], Controller]


@dataclass(frozen=True)
class Job:
    """One run to do: everything must be picklable for the worker process."""

    scenario: Scenario
    controller_name: str
    factory: ControllerFactory
    seed: int
    out_dir: Path
    queue_lanes: tuple[str, ...]
    watches: tuple[SignalWatch, ...] = ()


def run_job(job: Job) -> RunMetrics:
    """Run one job and compute its metrics (executed in a worker process)."""
    files, use = run_one(job.scenario, job.factory(), job.seed, job.out_dir, job.watches)
    return compute_metrics(
        scenario=job.scenario.name,
        controller=job.controller_name,
        seed=job.seed,
        tripinfo=files.tripinfo,
        lanedata=files.lanedata,
        statistics=files.statistics,
        queue_lanes=set(job.queue_lanes),
        sim_end_s=job.scenario.end_s,
        phase_changes_per_hour=use.phase_changes_per_hour,
        main_green_share=use.main_green_share,
    )


def run_jobs(jobs: list[Job], workers: int) -> list[RunMetrics]:
    """Run jobs in parallel worker processes; results in the order of ``jobs``.

    The "spawn" start method gives every worker a clean Python, the same on
    Windows, macOS and Linux.
    """
    if workers <= 1:
        return [run_job(job) for job in jobs]
    context = multiprocessing.get_context("spawn")
    with context.Pool(processes=workers) as pool:
        return pool.map(run_job, jobs, chunksize=1)
