"""Run a demand scenario in SUMO and count what passed the counting points.

Calibration is judged on what the *simulation* does, not on what the route
sampler intended: if the roads jam, fewer vehicles pass a counting point than
were sent, and that must show up in the calibration table.

Counting uses SUMO's vehicle route output with the time each vehicle left
each edge. A vehicle "passes" an edge when it leaves it, and "makes a turn"
from edge A to edge B when it leaves A for B. Only passes inside the analysis
hour are counted. One method serves both FDOT road counts and turning counts.
"""

from __future__ import annotations

import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from omniflow.sumo_tools import sumo_binary


@dataclass(frozen=True)
class RunFiles:
    """Output files of one simulation run."""

    vehroutes: Path
    tripinfo: Path
    statistics: Path
    warnings: Path


def run_scenario(
    net_file: Path,
    routes_file: Path,
    out_dir: Path,
    *,
    seed: int,
    end: int,
    additional: Path | None = None,
) -> RunFiles:
    """Simulate a scenario once and write the outputs needed for calibration.

    Args:
        net_file: The SUMO network.
        routes_file: The demand.
        out_dir: Folder for the output files.
        seed: Simulation seed: which random "day" of arrivals.
        end: Simulated seconds.
        additional: Optional extra SUMO input, for example signal programs.

    Raises:
        RuntimeError: If SUMO fails.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    files = RunFiles(
        vehroutes=out_dir / f"vehroutes_seed{seed}.xml",
        tripinfo=out_dir / f"tripinfo_seed{seed}.xml",
        statistics=out_dir / f"statistics_seed{seed}.xml",
        warnings=out_dir / f"warnings_seed{seed}.txt",
    )
    command = [
        str(sumo_binary("sumo")),
        f"--net-file={net_file}",
        f"--route-files={routes_file}",
        f"--seed={seed}",
        f"--end={end}",
        "--no-step-log=true",
        f"--error-log={files.warnings}",
        f"--vehroute-output={files.vehroutes}",
        "--vehroute-output.exit-times=true",
        "--vehroute-output.write-unfinished=true",
        f"--tripinfo-output={files.tripinfo}",
        "--tripinfo-output.write-unfinished=true",
        f"--statistic-output={files.statistics}",
    ]
    if additional is not None:
        command.append(f"--additional-files={additional}")
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"sumo failed:\n{completed.stdout[-2000:]}\n{completed.stderr[-2000:]}")
    return files


@dataclass(frozen=True)
class PassageCounts:
    """How many vehicles left each edge, and made each turn, in a time window.

    Attributes:
        edges: Vehicles that left each edge.
        turns: Vehicles that went from one edge directly onto the next.
    """

    edges: Counter[str]
    turns: Counter[tuple[str, str]]


def count_passages(vehroute_file: Path, *, begin: float, end: float) -> PassageCounts:
    """Count edge passages and turns with exit times in ``[begin, end)``.

    Vehicles that never entered the network have no route record and pass
    nothing, which is correct: they did not pass the counting point.
    """
    edges: Counter[str] = Counter()
    turns: Counter[tuple[str, str]] = Counter()
    for _, element in ET.iterparse(vehroute_file, events=("end",)):
        if element.tag != "vehicle":
            continue
        # A rerouted vehicle has its routes inside a <routeDistribution>; the
        # last route is the one it finally drove.
        routes = list(element.iter("route"))
        if routes:
            route = routes[-1]
            names = route.get("edges", "").split()
            exits = [float(t) for t in route.get("exitTimes", "").split()]
            for i, (edge, exit_time) in enumerate(zip(names, exits, strict=False)):
                if exit_time < 0 or not (begin <= exit_time < end):
                    continue
                edges[edge] += 1
                if i + 1 < len(names):
                    turns[(edge, names[i + 1])] += 1
        element.clear()
    return PassageCounts(edges=edges, turns=turns)


@dataclass(frozen=True)
class RunStatistics:
    """Health of one run, from SUMO's statistics output.

    Attributes:
        loaded: Vehicles that SUMO created from the demand.
        inserted: Vehicles that managed to enter the network.
        waiting: Vehicles still waiting outside the network at the end.
        teleports: Vehicles SUMO moved forward after being stuck too long.
        collisions: Collisions (should be zero).
        mean_travel_time_s: Average trip duration of vehicles that entered.
        mean_time_loss_s: Average time lost compared with free driving.
    """

    loaded: int
    inserted: int
    waiting: int
    teleports: int
    collisions: int
    mean_travel_time_s: float
    mean_time_loss_s: float


def read_statistics(statistics_file: Path) -> RunStatistics:
    """Read the parts of SUMO's statistics output that show whether a run is healthy."""
    root = ET.parse(statistics_file).getroot()
    vehicles = root.find("vehicles")
    teleports = root.find("teleports")
    safety = root.find("safety")
    trips = root.find("vehicleTripStatistics")
    assert vehicles is not None and teleports is not None and safety is not None
    assert trips is not None
    return RunStatistics(
        loaded=int(vehicles.get("loaded", 0)),
        inserted=int(vehicles.get("inserted", 0)),
        waiting=int(vehicles.get("waiting", 0)),
        teleports=int(teleports.get("total", 0)),
        collisions=int(safety.get("collisions", 0)),
        mean_travel_time_s=float(trips.get("duration", 0)),
        mean_time_loss_s=float(trips.get("timeLoss", 0)),
    )


_TELEPORT = re.compile(r"Teleporting vehicle '[^']+'; waited too long \((\w+)\), lane='([^']+)'")


def teleport_lanes(warnings_file: Path) -> Counter[tuple[str, str]]:
    """Count teleports by (reason, edge) from SUMO's warning log.

    SUMO "teleports" a vehicle that has been stuck for 5 minutes: it removes
    it and puts it further along its route. Where this happens shows where the
    network jams. The reason is "yield" (waiting for a gap that never came),
    "jam" (queue not moving) or "wrongLane".
    """
    counts: Counter[tuple[str, str]] = Counter()
    for line in warnings_file.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _TELEPORT.search(line)
        if match:
            reason, lane = match.groups()
            counts[(reason, lane.rsplit("_", 1)[0])] += 1
    return counts
