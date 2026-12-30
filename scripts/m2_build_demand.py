"""Milestone 2 entry point: build the calibrated peak demand and check it.

Run it from the repository root::

    uv run python scripts/m2_build_demand.py

What it does, in order:

1. Uses the frozen FDOT snapshot in ``data/counts/fdot/`` and checks its
   fingerprints (downloads a new one only with ``--refresh-fdot``).
2. Writes ``data/counts/turning_movements.csv`` (the list of movements to
   count) if it does not exist yet. Counts already entered are never touched.
3. Matches the FDOT stations and the counted turning movements to the network.
4. Builds the calibrated peak scenario ``network/demand/peak.rou.xml``.
5. Runs a light synthetic scenario once (stage A: does the network run?).
6. Times the signals provisionally (Webster) and simulates the peak scenario
   with the validation seeds.
7. Writes the tables, the figure and the summary to ``results/m2_demand/``.
"""

from __future__ import annotations

import argparse
import sys

import sumolib

from omniflow.config import SIM_END_S, VALIDATION_SEEDS
from omniflow.demand.calibration import summarize
from omniflow.demand.counts import write_turning_template
from omniflow.demand.fdot import download_fdot_snapshot, verify_fdot_snapshot
from omniflow.demand.pipeline import (
    build_peak_demand,
    build_synthetic_demand,
    check_calibration,
    load_counts,
    provisional_signal_timing,
)
from omniflow.demand.report import (
    aadt_jumps,
    over_capacity_signals,
    plot_calibration,
    render_summary,
    stuck_locations,
    write_calibration_csv,
    write_locations_csv,
)
from omniflow.demand.simulate import read_statistics, run_scenario
from omniflow.network.area import DELAND_STUDY_AREA
from omniflow.network.inventory import read_signal_inventory
from omniflow.paths import (
    DELAND_NET,
    DEMAND_DIR,
    FDOT_SNAPSHOT_DIR,
    M2_RESULTS_DIR,
    REPO_ROOT,
    RESULTS_DIR,
    TURNING_MOVEMENTS_CSV,
)

WORK_DIR = RESULTS_DIR / "raw" / "m2_demand"
PEAK_ROUTES = DEMAND_DIR / "peak.rou.xml"


def main() -> int:
    """Build and check the demand; return a process exit code."""
    parser = argparse.ArgumentParser(description="Build and check the peak demand (M2).")
    parser.add_argument(
        "--refresh-fdot",
        action="store_true",
        help="Download a NEW FDOT snapshot first. Counts may change, so every later result "
        "can change. Use deliberately.",
    )
    args = parser.parse_args()

    print("OmniFlow M2: demand and calibration")
    if args.refresh_fdot or not (FDOT_SNAPSHOT_DIR / "fdot_snapshot.meta.json").is_file():
        print("  Downloading the FDOT snapshot ...")
        download_fdot_snapshot(DELAND_STUDY_AREA, FDOT_SNAPSHOT_DIR)
    fdot_meta = verify_fdot_snapshot(FDOT_SNAPSHOT_DIR)
    print(f"  FDOT snapshot : downloaded {fdot_meta['downloaded_at_utc']}, verified")

    signals = read_signal_inventory(DELAND_NET)
    net = sumolib.net.readNet(str(DELAND_NET), withPrograms=True)
    if write_turning_template(TURNING_MOVEMENTS_CSV, net, signals):
        print(f"  Wrote the turning-count template {TURNING_MOVEMENTS_CSV.relative_to(REPO_ROOT)}")

    inputs = load_counts(DELAND_NET, FDOT_SNAPSHOT_DIR, TURNING_MOVEMENTS_CSV, DELAND_STUDY_AREA)
    print(
        f"  Counts        : {len(inputs.links)} FDOT stations matched, "
        f"{len(inputs.turns)} turning movements counted, {len(inputs.pending)} still to count"
    )

    build = build_peak_demand(DELAND_NET, inputs, PEAK_ROUTES, WORK_DIR)
    print(
        f"  Peak demand   : {PEAK_ROUTES.relative_to(REPO_ROOT).as_posix()} "
        f"({build.flows.flows} flows, {build.flows.expected_vehicles} vehicles expected)"
    )

    synthetic_routes = WORK_DIR / "synthetic.rou.xml"
    build_synthetic_demand(DELAND_NET, synthetic_routes)
    synthetic_files = run_scenario(
        DELAND_NET, synthetic_routes, WORK_DIR / "synthetic", seed=2, end=SIM_END_S
    )
    synthetic = read_statistics(synthetic_files.statistics)
    print(f"  Stage A       : {synthetic.inserted} of {synthetic.loaded} vehicles entered")

    tls_file = WORK_DIR / "provisional_webster_tls.add.xml"
    provisional_signal_timing(DELAND_NET, build.sampled_file, tls_file)
    print(f"  Checking      : simulating seeds {VALIDATION_SEEDS} (a few minutes) ...")
    check = check_calibration(
        DELAND_NET, PEAK_ROUTES, inputs, VALIDATION_SEEDS, WORK_DIR / "check", additional=tls_file
    )

    write_locations_csv(build, M2_RESULTS_DIR / "count_locations.csv")
    write_calibration_csv(check.rows, VALIDATION_SEEDS, M2_RESULTS_DIR / "calibration.csv")
    plot_calibration(check.rows, M2_RESULTS_DIR / "calibration.png")
    summary = render_summary(
        build=build,
        rows=check.rows,
        seeds=VALIDATION_SEEDS,
        statistics=check.statistics,
        synthetic=synthetic,
        over_capacity=over_capacity_signals(tls_file, signals),
        stuck=stuck_locations(check.teleports, DELAND_NET),
        data_notes=aadt_jumps(FDOT_SNAPSHOT_DIR),
        fdot_meta=fdot_meta,
    )
    (M2_RESULTS_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")

    in_sample = summarize([r for r in check.rows if not r.holdout])
    holdout = summarize([r for r in check.rows if r.holdout])
    print(
        f"  GEH below 5   : {in_sample.below_target} of {in_sample.locations} calibration "
        f"locations, {holdout.below_target} of {holdout.locations} held-out locations"
    )
    print(f"  Reports       : {M2_RESULTS_DIR.relative_to(REPO_ROOT).as_posix()}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
