"""Make traffic demand: candidate routes, and routes that match the counts.

Two SUMO tools do the work:

* ``randomTrips.py`` invents random trips across the network and routes them
  (fastest path). Most trips start and end at the edge of the map, as through
  traffic does. Used twice: for the *synthetic* scenario (stage A: something
  that runs) and to produce a large set of *candidate routes*.
* ``routeSampler.py`` picks routes from the candidates, as often as needed,
  so that the number of vehicles passing each counted road (and making each
  counted turn) matches the counts.

Both tools are seeded, so the same inputs always give the same routes.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from omniflow.sumo_tools import sumo_binary, sumo_tool

#: Most trips start and end at the map's edge: an edge on the boundary is
#: this many times more likely to be a trip's origin or destination.
FRINGE_FACTOR = 10
#: Trips shorter than this (metres, straight line) are not generated.
MIN_TRIP_DISTANCE_M = 300


def _run_tool(args: list[str], cwd: Path | None = None) -> None:
    """Run a SUMO Python tool; ``cwd`` keeps files it writes by default out of the repo."""
    completed = subprocess.run(
        [sys.executable, *args], capture_output=True, text=True, check=False, cwd=cwd
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{Path(args[0]).name} failed:\n{completed.stdout[-2000:]}\n{completed.stderr[-2000:]}"
        )


#: How strongly the router prefers important roads over side streets, on top
#: of travel time (duarouter's ``--weights.priority-factor``). With every
#: downtown street at 30 mph, pure fastest paths cut through side streets;
#: real drivers prefer the main roads.
PRIORITY_FACTOR = 1.0


def random_routes(
    net_file: Path, routes_file: Path, *, begin: int, end: int, period: float, seed: int
) -> None:
    """Generate random trips with ``randomTrips.py`` and route them with ``duarouter``.

    Args:
        net_file: The SUMO network.
        routes_file: Where to write the routes.
        begin: First departure time (s).
        end: Last departure time (s).
        period: Seconds between two trips on average (1.0 means 3600 per hour).
        seed: Random seed.
    """
    routes_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        trips = Path(tmp) / "trips.xml"
        _run_tool(
            [
                str(sumo_tool("randomTrips.py")),
                f"--net-file={net_file}",
                f"--output-trip-file={trips}",
                f"--begin={begin}",
                f"--end={end}",
                f"--period={period}",
                f"--seed={seed}",
                f"--fringe-factor={FRINGE_FACTOR}",
                f"--min-distance={MIN_TRIP_DISTANCE_M}",
                "--validate",
            ],
            # --validate routes the trips and writes routes.rou.xml into the
            # current folder; run it in the temporary folder instead.
            cwd=Path(tmp),
        )
        routed = Path(tmp) / "routed.rou.xml"
        completed = subprocess.run(
            [
                str(sumo_binary("duarouter")),
                f"--net-file={net_file}",
                f"--route-files={trips}",
                f"--output-file={routed}",
                f"--weights.priority-factor={PRIORITY_FACTOR}",
                "--remove-loops=true",
                "--no-warnings=true",
                "--no-step-log=true",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"duarouter failed:\n{completed.stderr[-2000:]}")
        routes_file.write_bytes(routed.read_bytes())


def unique_routes(routes_file: Path, out_file: Path) -> int:
    """Write each distinct route of a route file once, with how often it occurred.

    ``randomTrips`` produces many vehicles that take exactly the same route.
    ``routeSampler`` would treat each copy as a separate candidate; removing
    the copies makes its output one flow per distinct route.

    Returns:
        The number of distinct routes.
    """
    counts: Counter[str] = Counter()
    for route in ET.parse(routes_file).getroot().iter("route"):
        counts[route.get("edges", "")] += 1
    ordered = sorted(counts.items(), key=lambda item: item[0])
    lines = "".join(
        f'    <route id="c{i}" edges="{edges}"/>  <!-- generated {n} times -->\n'
        for i, (edges, n) in enumerate(ordered)
    )
    out_file.write_text(f"<routes>\n{lines}</routes>\n", encoding="utf-8", newline="\n")
    return len(ordered)


@dataclass(frozen=True)
class EdgeTarget:
    """How many vehicles should pass one edge during the demand period."""

    edge: str
    vehicles: int


@dataclass(frozen=True)
class TurnTarget:
    """How many vehicles should go from one edge to the next during the demand period."""

    from_edge: str
    to_edge: str
    vehicles: int


def write_count_files(
    edge_targets: list[EdgeTarget],
    turn_targets: list[TurnTarget],
    edgedata_file: Path,
    turns_file: Path,
    *,
    begin: int,
    end: int,
) -> None:
    """Write the count targets in the XML formats ``routeSampler`` reads.

    One interval covers the whole demand period, so the targets are numbers
    of vehicles over that period (not per hour).
    """
    edgedata_file.parent.mkdir(parents=True, exist_ok=True)
    edge_rows = "".join(
        f'        <edge id="{t.edge}" entered="{t.vehicles}"/>\n'
        for t in sorted(edge_targets, key=lambda t: t.edge)
    )
    edgedata_file.write_text(
        "<data>\n"
        f'    <interval id="counts" begin="{begin}" end="{end}">\n'
        f"{edge_rows}"
        "    </interval>\n"
        "</data>\n",
        encoding="utf-8",
        newline="\n",
    )
    turn_rows = "".join(
        f'        <edgeRelation from="{t.from_edge}" to="{t.to_edge}" count="{t.vehicles}"/>\n'
        for t in sorted(turn_targets, key=lambda t: (t.from_edge, t.to_edge))
    )
    turns_file.write_text(
        "<data>\n"
        f'    <interval id="counts" begin="{begin}" end="{end}">\n'
        f"{turn_rows}"
        "    </interval>\n"
        "</data>\n",
        encoding="utf-8",
        newline="\n",
    )


def sample_routes(
    candidates_file: Path,
    edgedata_file: Path,
    turns_file: Path,
    sampled_file: Path,
    *,
    begin: int,
    end: int,
    seed: int,
    mismatch_file: Path | None = None,
) -> None:
    """Pick routes from the candidates so that the counts are matched.

    Writes one vehicle per sampled route (``sampled_file``); use
    ``write_flows`` to turn them into the scenario's route file.
    """
    args = [
        str(sumo_tool("routeSampler.py")),
        f"--route-files={candidates_file}",
        f"--edgedata-files={edgedata_file}",
        f"--turn-files={turns_file}",
        f"--output-file={sampled_file}",
        f"--begin={begin}",
        f"--end={end}",
        f"--seed={seed}",
    ]
    if mismatch_file is not None:
        args.append(f"--mismatch-output={mismatch_file}")
    sampled_file.parent.mkdir(parents=True, exist_ok=True)
    _run_tool(args)


@dataclass(frozen=True)
class FlowSummary:
    """What ``write_flows`` wrote.

    Attributes:
        flows: Number of flows (one per distinct route).
        expected_vehicles: Expected number of vehicles over the whole period.
    """

    flows: int
    expected_vehicles: int


def write_flows(
    sampled_file: Path, routes_file: Path, *, begin: int, end: int, prefix: str, header: str
) -> FlowSummary:
    """Turn sampled vehicles into one random (Poisson) flow per distinct route.

    A route that was sampled ``n`` times becomes a flow whose vehicles arrive
    at random with an average of ``n`` over the period. Which vehicles arrive
    exactly when is decided by the simulation's seed, so each seed is a
    different random "day" with the same average traffic. Rates are written
    with 10 significant digits, so rounding cannot change the totals.

    Args:
        sampled_file: ``routeSampler`` output (one vehicle per sample).
        routes_file: The scenario route file to write.
        begin: Start of the demand period (s).
        end: End of the demand period (s).
        prefix: Start of every flow ID.
        header: XML comment to put at the top of the file.
    """
    counts: Counter[str] = Counter()
    for vehicle in ET.parse(sampled_file).getroot().iter("vehicle"):
        route = vehicle.find("route")
        if route is not None:
            counts[route.get("edges", "")] += 1
    duration = end - begin
    lines = []
    for i, (edges, n) in enumerate(sorted(counts.items())):
        lines.append(
            f'    <flow id="{prefix}{i}" begin="{begin}" end="{end}" '
            f'period="exp({n / duration:.10g})" departLane="best" departSpeed="max">\n'
            f'        <route edges="{edges}"/>\n'
            "    </flow>\n"
        )
    routes_file.parent.mkdir(parents=True, exist_ok=True)
    routes_file.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"{header}\n"
        "<routes>\n" + "".join(lines) + "</routes>\n",
        encoding="utf-8",
        newline="\n",
    )
    return FlowSummary(flows=len(counts), expected_vehicles=sum(counts.values()))
