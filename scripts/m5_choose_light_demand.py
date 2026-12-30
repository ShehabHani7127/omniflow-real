"""Milestone 5: choose the demand level of the hypothetical light scenario.

Run it from the repository root, after M3::

    uv run python scripts/m5_choose_light_demand.py

Runs the three baselines on validation seed 100 with the peak demand thinned
to 50%, 40%, 30%, 20% and 10% (every flow's rate multiplied, see
``write_scaled_routes``), writes ``results/m5_stress/light_demand_probe.csv``
and prints the largest fraction at which no baseline has a teleport and every
vehicle enters the network (about 10 minutes on 2 cores). That fraction is
``LIGHT_DEMAND_SCALE``. Only a validation seed is used: the test seeds stay
untouched until the final runs.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

from omniflow.config import SIM_END_S
from omniflow.control.baselines import (
    build_baseline_plans,
    controller_factories,
    queue_lanes,
    signal_watches,
)
from omniflow.paths import (
    ACTUATED_PROGRAMS,
    DELAND_NET,
    DEMAND_DIR,
    FIXED_TIME_PROGRAMS,
    M5_RESULTS_DIR,
    REPO_ROOT,
    RESULTS_DIR,
)
from omniflow.runner import Job, Scenario, run_jobs
from omniflow.stress.scenarios import (
    LIGHT_CANDIDATES,
    LIGHT_CHOICE_SEED,
    LIGHT_DEMAND_SCALE,
    choose_light_scale,
    write_scaled_routes,
)

FIELDS = ["scale", "controller", "seed", "cohort", "not_inserted", "unfinished", "teleports",
          "mean_delay_s"]  # fmt: skip


def main() -> int:
    """Probe the candidate demand levels; return a process exit code."""
    parser = argparse.ArgumentParser(description="Choose the M5 light demand level.")
    parser.add_argument("--workers", type=int, default=min(2, os.cpu_count() or 1))
    args = parser.parse_args()

    print("OmniFlow M5: choosing the light demand level (validation seed only)")
    routes = DEMAND_DIR / "peak.rou.xml"
    design = build_baseline_plans(DELAND_NET, routes, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
    lanes, watches = queue_lanes(design.timings), signal_watches(design)
    factories = controller_factories(DELAND_NET, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
    raw = RESULTS_DIR / "raw" / "m5_light_probe"
    jobs = []
    for scale in LIGHT_CANDIDATES:
        scaled = write_scaled_routes(routes, scale, raw / f"light{scale}.rou.xml")
        scenario = Scenario(f"light{scale}", DELAND_NET, scaled, SIM_END_S)
        jobs += [Job(scenario, name, factory, LIGHT_CHOICE_SEED, raw, lanes, watches)
                 for name, factory in factories.items()]  # fmt: skip
    print(f"  Running       : {len(jobs)} simulations on {args.workers} workers ...")
    rows = [
        {"scale": float(r.scenario.removeprefix("light")), "controller": r.controller,
         "seed": r.seed, "cohort": r.cohort, "not_inserted": r.not_inserted,
         "unfinished": r.unfinished, "teleports": r.teleports,
         "mean_delay_s": round(r.mean_delay_s, 3)}
        for r in run_jobs(jobs, args.workers)
    ]  # fmt: skip
    M5_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = M5_RESULTS_DIR / "light_demand_probe.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(f"  x{row['scale']:<4} {row['controller']:13s} teleports {row['teleports']:4d}, "
              f"never entered {row['not_inserted']:4d}, "
              f"delay {row['mean_delay_s']:7.1f} s")  # fmt: skip
    chosen = choose_light_scale(rows)
    print(f"  Chosen        : {chosen} (written to {out.relative_to(REPO_ROOT).as_posix()})")
    if chosen != LIGHT_DEMAND_SCALE:
        print(f"  NOTE: LIGHT_DEMAND_SCALE in omniflow.stress.scenarios is {LIGHT_DEMAND_SCALE}; "
              "update it to the chosen value.")  # fmt: skip
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
