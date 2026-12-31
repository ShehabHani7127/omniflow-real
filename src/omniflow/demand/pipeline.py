"""The M2 demand pipeline: from counts to a calibrated peak scenario, and its check.

Steps (each one is a function in this package):

1. Match the FDOT stations and the turning counts to network edges.
2. Generate many random candidate routes.
3. Turn the counts into targets for the whole simulated period.
4. Let ``routeSampler`` pick candidate routes until every target is met.
5. Write the chosen routes as random (Poisson) flows: the peak scenario.
6. Check: simulate the scenario with several seeds and compare the simulated
   traffic at every counting location with its count (GEH).

Hold-out locations are left out of steps 3-4 and used only in step 6.
"""

from __future__ import annotations

import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import sumolib

from omniflow.config import ANALYSIS_BEGIN_S, ANALYSIS_END_S, ANALYSIS_S, SIM_END_S
from omniflow.demand.calibration import CalibrationRow, geh
from omniflow.demand.counts import PendingCount, TurnCount, read_turning_counts
from omniflow.demand.fdot import read_fdot_stations
from omniflow.demand.locations import LinkLocation, UnmatchedStation, match_fdot_stations
from omniflow.demand.routes import (
    EdgeTarget,
    FlowSummary,
    TurnTarget,
    random_routes,
    sample_routes,
    unique_routes,
    write_count_files,
    write_flows,
)
from omniflow.demand.simulate import (
    RunStatistics,
    count_passages,
    read_statistics,
    run_scenario,
    teleport_lanes,
)
from omniflow.network.area import BoundingBox
from omniflow.network.inventory import read_signal_inventory
from omniflow.sumo_tools import sumo_tool, sumo_version

#: Seconds between candidate trips (0.2 s: 27,000 candidate trips in 90 minutes).
CANDIDATE_PERIOD_S = 0.2
#: Seed for the candidate trips.
CANDIDATE_SEED = 1
#: Seed for routeSampler.
SAMPLER_SEED = 42
#: Seconds between trips of the light synthetic scenario (stage A).
SYNTHETIC_PERIOD_S = 2.0


@dataclass(frozen=True)
class DemandInputs:
    """Every count, matched to the network."""

    links: list[LinkLocation]
    unmatched: list[UnmatchedStation]
    turns: list[TurnCount]
    pending: list[PendingCount]


def load_counts(
    net_file: Path, fdot_dir: Path, turning_csv: Path, bbox: BoundingBox
) -> DemandInputs:
    """Read the FDOT snapshot and the turning counts and match them to the network."""
    net = sumolib.net.readNet(str(net_file), withPrograms=True)
    links, unmatched = match_fdot_stations(read_fdot_stations(fdot_dir), net, bbox)
    turns, pending = read_turning_counts(turning_csv, net, read_signal_inventory(net_file))
    return DemandInputs(links=links, unmatched=unmatched, turns=turns, pending=pending)


def targets_for_period(inputs: DemandInputs) -> tuple[list[EdgeTarget], list[TurnTarget]]:
    """Turn hourly counts into vehicle targets for the whole simulated period.

    The demand runs at the counted hourly rate for the whole simulation
    (warm-up, analysis hour and cool-down), so targets are hourly volumes
    times the simulated hours. An FDOT count covers both directions; it is
    split evenly between them, because FDOT does not say which direction is
    busier in the afternoon. Hold-out locations get no target.
    """
    hours = SIM_END_S / 3600
    edges = [
        EdgeTarget(edge, round(link.station.design_hour_two_way * hours / len(link.edges)))
        for link in inputs.links
        if not link.holdout
        for edge in link.edges
    ]
    turns = [
        TurnTarget(t.from_edge, t.to_edge, round(t.vehicles_per_hour * hours))
        for t in inputs.turns
        if not t.holdout
    ]
    return edges, turns


def provenance_header(inputs: DemandInputs, flows: FlowSummary) -> str:
    """Return the XML comment written at the top of the peak route file."""
    in_sample = [link for link in inputs.links if not link.holdout]
    lines = [
        f"Built by scripts/m2_build_demand.py with Eclipse SUMO {sumo_version()} tools",
        "(randomTrips, duarouter, routeSampler). Do not edit by hand: rebuild it.",
        f"Targets: {len(in_sample)} FDOT stations (AADT x K, design hour, both directions",
        f"split evenly) and {sum(not t.holdout for t in inputs.turns)} counted turning movements.",
        f"Candidate seed {CANDIDATE_SEED}, sampler seed {SAMPLER_SEED}.",
        f"Demand: constant rate from 0 to {SIM_END_S} s; {flows.flows} flows (one per distinct",
        f"route), {flows.expected_vehicles} vehicles expected over the whole period.",
        "FDOT data: Florida Department of Transportation,",
        "Transportation Data and Analytics Office.",
    ]
    body = "\n".join(f"    {line}" for line in lines)
    if "--" in body:
        raise ValueError("Header text must not contain '--'")
    return "<!--\n" + body + "\n-->"


@dataclass(frozen=True)
class DemandBuild:
    """What ``build_peak_demand`` produced."""

    inputs: DemandInputs
    candidates: int
    flows: FlowSummary
    sampled_file: Path


def build_peak_demand(
    net_file: Path, inputs: DemandInputs, routes_file: Path, work_dir: Path
) -> DemandBuild:
    """Build the calibrated peak scenario's route file (steps 2-5)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    candidates = work_dir / "candidates.rou.xml"
    random_routes(
        net_file,
        candidates,
        begin=0,
        end=SIM_END_S,
        period=CANDIDATE_PERIOD_S,
        seed=CANDIDATE_SEED,
    )
    distinct = work_dir / "candidates_distinct.rou.xml"
    n_candidates = unique_routes(candidates, distinct)

    edge_targets, turn_targets = targets_for_period(inputs)
    edgedata, turns = work_dir / "edge_counts.xml", work_dir / "turn_counts.xml"
    write_count_files(edge_targets, turn_targets, edgedata, turns, begin=0, end=SIM_END_S)

    sampled = work_dir / "sampled.rou.xml"
    sample_routes(
        distinct,
        edgedata,
        turns,
        sampled,
        begin=0,
        end=SIM_END_S,
        seed=SAMPLER_SEED,
        mismatch_file=work_dir / "sampler_mismatch.xml",
    )
    # Write once to count the flows, then again with the final header.
    summary = write_flows(sampled, routes_file, begin=0, end=SIM_END_S, prefix="peak", header="")
    write_flows(
        sampled,
        routes_file,
        begin=0,
        end=SIM_END_S,
        prefix="peak",
        header=provenance_header(inputs, summary),
    )
    return DemandBuild(inputs=inputs, candidates=n_candidates, flows=summary, sampled_file=sampled)


def build_synthetic_demand(net_file: Path, routes_file: Path) -> None:
    """Stage A: light random traffic, only to check that the network runs."""
    random_routes(net_file, routes_file, begin=0, end=SIM_END_S, period=SYNTHETIC_PERIOD_S, seed=2)


def provisional_signal_timing(net_file: Path, sampled_file: Path, out_file: Path) -> None:
    """Time every signal for the sampled demand with Webster's method (SUMO's tool).

    Used only for the calibration check, so that a jam is not just the
    untuned default plans netconvert writes. Realistic plans are milestone M3.
    """
    completed = subprocess.run(
        [
            sys.executable,
            str(sumo_tool("tlsCycleAdaptation.py")),
            f"--net-file={net_file}",
            f"--route-files={sampled_file}",
            f"--output-file={out_file}",
            f"--begin={ANALYSIS_BEGIN_S}",
            "--max-cycle=150",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"tlsCycleAdaptation failed:\n{completed.stderr[-2000:]}")


@dataclass(frozen=True)
class CalibrationCheck:
    """Result of simulating the peak scenario with several seeds."""

    rows: list[CalibrationRow]
    statistics: dict[int, RunStatistics]
    teleports: Counter[tuple[str, str]]


def check_calibration(
    net_file: Path,
    routes_file: Path,
    inputs: DemandInputs,
    seeds: tuple[int, ...],
    work_dir: Path,
    *,
    additional: Path | None = None,
    workers: int = 4,
) -> CalibrationCheck:
    """Simulate every seed and compare simulated volumes with the counts (step 6).

    Seeds run in parallel; each run is independent and fully seeded, so the
    order does not matter.
    """

    def one(
        seed: int,
    ) -> tuple[int, RunStatistics, Counter[str], Counter[tuple[str, str]], Counter]:
        files = run_scenario(
            net_file, routes_file, work_dir, seed=seed, end=SIM_END_S, additional=additional
        )
        passages = count_passages(files.vehroutes, begin=ANALYSIS_BEGIN_S, end=ANALYSIS_END_S)
        stats = read_statistics(files.statistics)
        return seed, stats, passages.edges, passages.turns, teleport_lanes(files.warnings)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = sorted(pool.map(one, seeds))

    hours = ANALYSIS_S / 3600
    rows = []
    for link in inputs.links:
        per_seed = tuple(round(sum(r[2][e] for e in link.edges) / hours) for r in results)
        mean = sum(per_seed) / len(per_seed)
        s = link.station
        rows.append(
            CalibrationRow(
                location_id=link.location_id,
                kind="road (both directions)",
                description=f"{link.street} (FDOT: {s.description})",
                source=f"FDOT AADT {s.aadt} ({s.year}, flag {s.aadt_flag or '?'}) x K {s.k_pct:g}%",
                target_veh_h=round(s.design_hour_two_way, 1),
                simulated_veh_h=round(mean, 1),
                simulated_per_seed=per_seed,
                geh=round(geh(mean, s.design_hour_two_way), 2),
                holdout=link.holdout,
            )
        )
    for turn in inputs.turns:
        key = (turn.from_edge, turn.to_edge)
        per_seed = tuple(round(r[3][key] / hours) for r in results)
        mean = sum(per_seed) / len(per_seed)
        rows.append(
            CalibrationRow(
                location_id=turn.location_id,
                kind="turning movement",
                description=f"#{turn.signal_no} {turn.intersection}: from {turn.approach}, "
                f"{turn.movement}",
                source=turn.sources,
                target_veh_h=float(turn.vehicles_per_hour),
                simulated_veh_h=round(mean, 1),
                simulated_per_seed=per_seed,
                geh=round(geh(mean, turn.vehicles_per_hour), 2),
                holdout=turn.holdout,
            )
        )
    teleports: Counter[tuple[str, str]] = Counter()
    for r in results:
        teleports.update(r[4])
    return CalibrationCheck(
        rows=rows, statistics={r[0]: r[1] for r in results}, teleports=teleports
    )
