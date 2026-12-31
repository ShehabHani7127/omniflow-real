"""Milestone 3 entry point: run the baseline controllers and report the results.

Run it from the repository root::

    uv run python scripts/run_baselines.py

What it does:

1. Designs the signal plans from the calibrated peak demand and writes them
   to ``network/tls/`` (fixed-time: Webster with a Woodland green wave;
   actuated: the same phases with minimum and maximum greens).
2. Runs fixed-time, actuated and max-pressure control on the peak scenario
   with every test seed (about 20 minutes on a 4-core laptop).
3. Writes the per-run table, the summary with 95% confidence intervals, the
   paired comparisons, a figure and a Markdown summary to
   ``results/m3_baselines/``.

``--quick`` runs one seed only, writes nothing to ``results/m3_baselines/``,
and checks that every controller ran on the same vehicles. CI uses it.

``--report-only`` skips the simulations and rebuilds every report from the
committed ``results/m3_baselines/runs.csv`` (a few seconds).
"""

from __future__ import annotations

import argparse
import os
import sys

from omniflow.config import SIM_END_S, TEST_SEEDS
from omniflow.control.baselines import (
    CONTROLLER_NAMES,
    build_baseline_plans,
    controller_factories,
    queue_lanes,
    signal_watches,
    write_plans_csv,
)
from omniflow.control.sensing import SENSING_RANGE_M
from omniflow.metrics.report import (
    comparisons,
    plot_results,
    read_runs_csv,
    render_summary,
    replace_block,
    results_table_markdown,
    summary_table,
    write_comparisons_csv,
    write_runs_csv,
    write_summary_csv,
)
from omniflow.paths import (
    ACTUATED_PROGRAMS,
    DELAND_NET,
    DEMAND_DIR,
    FIXED_TIME_PROGRAMS,
    M3_RESULTS_DIR,
    REPO_ROOT,
    RESULTS_DIR,
)
from omniflow.runner import Job, Scenario, run_jobs
from omniflow.sumo_tools import sumo_version

PEAK = Scenario(
    name="peak",
    net_file=DELAND_NET,
    routes_file=DEMAND_DIR / "peak.rou.xml",
    end_s=SIM_END_S,
    description="peak: FDOT design-hour demand (network/demand/peak.rou.xml), 15 min warm-up, "
    "60 min analysis hour, 15 min cool-down",
)


NOTES = (
    "Fixed-time greens come from Webster's formula and are not limited by the maximum green "
    "(60 s) that binds actuated and max-pressure (DESIGN.md 6.1). In an overloaded network "
    "this lets fixed-time keep the main road green for longer.",
    "Max-pressure by design does not send vehicles into a road that is already full. When "
    "the blocks of Woodland Blvd downstream are jammed, it gives the green to the side "
    "streets instead; the main-road green share above shows how much.",
    "The test seeds were first run once with a max-pressure that counted vehicles only on the "
    "last lane before the stop line. On Woodland Blvd those lanes are much shorter than on "
    "the side streets (netconvert cuts the road at every side street and turn pocket), which "
    "broke the rule that every controller senses the same distance (DESIGN.md 6.1). That run "
    f"is not reported; max-pressure now counts vehicles within {SENSING_RANGE_M:g} m of the "
    "stop line. "
    "Fixed-time and actuated did not change.",
)


def main() -> int:
    """Run the baseline experiment; return a process exit code."""
    parser = argparse.ArgumentParser(description="Run the M3 baseline controllers.")
    parser.add_argument("--quick", action="store_true", help="One seed, no reports (for CI).")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Do not simulate: rebuild the reports from results/m3_baselines/runs.csv.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=min(4, os.cpu_count() or 1),
        help="Simulations run in parallel (default: up to 4).",
    )
    args = parser.parse_args()
    seeds = (TEST_SEEDS[0],) if args.quick else TEST_SEEDS
    out_dir = RESULTS_DIR / "raw" / ("m3_quick" if args.quick else "m3_baselines")

    print("OmniFlow M3: baseline controllers")
    design = build_baseline_plans(
        DELAND_NET, PEAK.routes_file, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS
    )
    print(
        f"  Signal plans  : {FIXED_TIME_PROGRAMS.relative_to(REPO_ROOT).as_posix()}, "
        f"{ACTUATED_PROGRAMS.relative_to(REPO_ROOT).as_posix()} (green wave {design.direction})"
    )
    factories = controller_factories(DELAND_NET, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
    lanes = queue_lanes(design.timings)
    watches = signal_watches(design)
    jobs = [
        Job(PEAK, name, factories[name], seed, out_dir, lanes, watches)
        for seed in seeds
        for name in CONTROLLER_NAMES
    ]
    if args.report_only:
        runs = read_runs_csv(M3_RESULTS_DIR / "runs.csv")
        print(f"  Report only   : {len(runs)} runs read from results/m3_baselines/runs.csv")
    else:
        print(f"  Running       : {len(jobs)} simulations on {args.workers} workers ...")
        runs = run_jobs(jobs, args.workers)
    for run in runs:
        print(
            f"    seed {run.seed} {run.controller:<13} delay {run.mean_delay_s:7.1f} s  "
            f"incomplete {run.incomplete_share:4.0%}  teleports {run.teleports}"
        )

    cohorts = {(r.seed, r.cohort) for r in runs}
    if len(cohorts) != len(seeds):
        print(f"  FAIL: controllers were measured on different vehicles: {sorted(cohorts)}")
        return 1
    if args.quick:
        print("  Quick check passed: every controller ran on the same vehicles.")
        return 0

    controllers = list(CONTROLLER_NAMES)
    table = summary_table(runs, controllers)
    pairs = [("actuated", "fixed-time"), ("max-pressure", "fixed-time"),
             ("max-pressure", "actuated")]  # fmt: skip
    rows = comparisons(runs, pairs)
    write_plans_csv(design, DELAND_NET, M3_RESULTS_DIR / "signal_plans.csv")
    write_runs_csv(runs, M3_RESULTS_DIR / "runs.csv")
    write_summary_csv(table, M3_RESULTS_DIR / "summary.csv")
    write_comparisons_csv(rows, M3_RESULTS_DIR / "comparisons.csv")
    plot_results(table, controllers, M3_RESULTS_DIR / "baseline_results.png")
    summary = render_summary(
        runs=runs,
        controllers=controllers,
        table=table,
        comparison_rows=rows,
        seeds=seeds,
        inputs={
            "network/deland.net.xml": DELAND_NET,
            "network/demand/peak.rou.xml": PEAK.routes_file,
            "network/tls/fixed_time.add.xml": FIXED_TIME_PROGRAMS,
            "network/tls/actuated.add.xml": ACTUATED_PROGRAMS,
        },
        sumo_version=sumo_version(),
        direction=design.direction,
        scenario_description=PEAK.description,
        notes=NOTES,
    )
    (M3_RESULTS_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    print(f"  Reports       : {M3_RESULTS_DIR.relative_to(REPO_ROOT).as_posix()}/")
    readme = REPO_ROOT / "README.md"
    readme_table = results_table_markdown(M3_RESULTS_DIR / "summary.csv")
    text = replace_block(readme.read_text(encoding="utf-8"), "m3-results", readme_table)
    readme.write_text(text, encoding="utf-8", newline="\n")
    print("  README.md     : results table updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
