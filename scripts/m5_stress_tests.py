"""Milestone 5: stress tests for every controller.

Run it from the repository root, after M3 and M4::

    uv run --extra rl python scripts/m5_stress_tests.py

1. Builds the scenario files in ``network/scenarios/`` (incident, event,
   emergency vehicles on the peak and on the light demand) from the committed
   network, demand and OSM snapshot.
2. Runs the three baselines and the three RL policies (the checkpoints chosen
   in M4) on the incident, event, emergency, light and light-emergency
   scenarios, and on both emergency scenarios with the shared priority layer
   too: 420 simulations on the 10 test seeds (about 3.5 hours on 4 cores).
3. Writes tables, figures and a summary to ``results/m5_stress/`` and the
   results table into README.md. Peak numbers are the M3 and M4 test runs.

``--report-only`` rebuilds the reports from the CSV files without simulating.
``--quick`` rebuilds the scenario files and runs fixed-time with priority on
the light emergency scenario for one seed (for CI).
"""

from __future__ import annotations

import argparse
import functools
import os
import sys

from omniflow.config import SIM_END_S, TEST_SEEDS
from omniflow.control.baselines import (
    CONTROLLER_NAMES,
    build_baseline_plans,
    controller_factories,
    queue_lanes,
    signal_watches,
)
from omniflow.control.priority import make_with_priority
from omniflow.metrics.report import fingerprint, read_runs_csv, replace_block, write_runs_csv
from omniflow.paths import (
    ACTUATED_PROGRAMS,
    DELAND_NET,
    DEMAND_DIR,
    EMERGENCY_ROUTES,
    EVENT_ROUTES,
    EVENT_SPEC,
    FIXED_TIME_PROGRAMS,
    INCIDENT_FILE,
    LIGHT_ROUTES,
    M3_RESULTS_DIR,
    M4_RESULTS_DIR,
    M5_RESULTS_DIR,
    OSM_SNAPSHOT,
    REPO_ROOT,
    RESULTS_DIR,
)
from omniflow.rl.evaluation import policy_factory, read_selection
from omniflow.runner import Job, Scenario, run_jobs
from omniflow.stress.report import (
    PRIORITY,
    ScenarioInfo,
    emergency_delays,
    emergency_row,
    emergency_trips,
    event_split_row,
    plot_emergency,
    plot_scenario_delays,
    read_emergency_csv,
    read_event_csv,
    render_stress_summary,
    scenario_tables,
    stress_table_markdown,
    write_emergency_csv,
    write_event_csv,
    write_scenario_summary_csv,
)
from omniflow.stress.scenarios import (
    LIGHT_DEMAND_SCALE,
    read_event_spec,
    write_emergency_routes,
    write_event_routes,
    write_incident,
    write_scaled_routes,
)
from omniflow.sumo_tools import sumo_version

PEAK_ROUTES = DEMAND_DIR / "peak.rou.xml"
LIGHT = Scenario("light", DELAND_NET, LIGHT_ROUTES, SIM_END_S)
INCIDENT = Scenario("incident", DELAND_NET, PEAK_ROUTES, SIM_END_S,
                    additional_files=(INCIDENT_FILE,))  # fmt: skip
EVENT = Scenario("event", DELAND_NET, PEAK_ROUTES, SIM_END_S, extra_route_files=(EVENT_ROUTES,))
EMERGENCY = Scenario("emergency", DELAND_NET, PEAK_ROUTES, SIM_END_S,
                     extra_route_files=(EMERGENCY_ROUTES,))  # fmt: skip
EMERGENCY_LIGHT = Scenario("emergency-light", DELAND_NET, LIGHT_ROUTES, SIM_END_S,
                           extra_route_files=(EMERGENCY_ROUTES,))  # fmt: skip
INFOS = [
    ScenarioInfo("peak", "peak (reference)", "Nothing: the M3/M4 peak, over capacity"),
    ScenarioInfo("incident", "incident",
                 "Woodland Blvd southbound closed south of New York Ave, 16:50-17:10; drivers "
                 "reroute"),
    ScenarioInfo("event", "event (placeholder size)",
                 "Extra trips leave the Stetson campus, 16:45-17:15 (size: "
                 "data/events/stetson_event.csv)"),
    ScenarioInfo("emergency", "emergency",
                 "Six emergency vehicles drive Woodland Blvd end to end, one every 10 minutes"),
    ScenarioInfo("light", "light (hypothetical)",
                 f"Every flow's rate x {LIGHT_DEMAND_SCALE} (exact thinning): not calibrated",
                 row=1),
    ScenarioInfo("emergency-light", "emergency, light traffic",
                 "The same six emergency vehicles on the light demand (no gridlock)",
                 reference="light", row=1),
]  # fmt: skip
EMERGENCY_SCENARIOS = (EMERGENCY, EMERGENCY_LIGHT)
NOTES: tuple[str, ...] = (
    "**Under overload the ranking does not move.** In the incident, event and emergency "
    "scenarios fixed-time stays best, and the best RL run (run 0) again beats max-pressure and "
    "ties actuated, exactly as at the peak (paired RL table). None of the disturbances changes "
    "which controller copes best with this jam.",
    "**Light traffic reverses the ranking.** Max-pressure, the worst controller in overload, "
    "is the best by far in light traffic (about 44 s against about 70 s). This fits the "
    "untested explanation of M4: in overload the 100 m sensing zones are full on every "
    "approach, so pressure says little; when queues fit inside the zones, it measures them "
    "well. It supports that explanation, it does not prove it. Fixed-time and actuated are "
    "nearly level (69 and 70 s). The RL runs were trained only on 75-100% of the peak's "
    "vehicles (DESIGN.md 7.5), "
    "so light traffic is outside anything they saw: runs 0 and 1 end 1-2 s behind fixed-time "
    "and actuated, run 2 about 19 s behind. They generalise without collapsing, but gain "
    "nothing.",
    "**The road closure lowers the mean delay for four of the six controllers** (change "
    "table; no clear change for max-pressure and RL run 0), with more throughput and fewer "
    "teleports. Likely reason, not tested: in the base scenario every driver keeps a fixed "
    "route however long the jam (no rerouting), so the closure is the only thing that makes "
    "drivers choose again, and it pushes some of them off the jammed corridor onto side "
    "streets with spare room. Real drivers already avoid jams, so this is a weakness of the "
    "static routes in an over-capacity scenario (compare M2's wrong route structure on New "
    "York Ave), not a reason to close roads.",
    "**The event lowers the mean delay only by mixing two groups.** The event's vehicles "
    "start inside the network and skip most of the wait at the map's edge, so their delay is "
    "lower; everyone else's delay changes by no clear amount (event table). In this overload "
    "the delay is set mainly by the wait to enter, which 400 extra vehicles inside the "
    "network barely touch. The event's size is a placeholder.",
    "**At the peak, emergency priority cannot help.** The emergency vehicles wait 300 s "
    "(fixed-time) to about 2,000 s (RL run 2) just to enter the network, and few trips finish "
    "(29-31 of 60 with fixed-time, 0-8 with the others). No controller's emergency delay "
    "changes clearly with priority: signals cannot clear a gridlocked queue in front of the "
    "vehicle. With fixed-time, priority even costs everyone else about 28 s. Likely reason, not "
    "tested: an emergency vehicle stuck in a queue near a signal keeps that signal's green for "
    "up to 120 s, at each of up to 10 signals, which takes green from the side streets and "
    "breaks the green wave. A rule that asks for green only while the vehicle can move might "
    "avoid that; it was not tried.",
    "**In light traffic, priority works for every controller.** Emergency delay falls by "
    "71-238 s, to 40-58 s, so with priority all controllers serve the emergency vehicles "
    "almost equally well. Everyone else's delay falls slightly too (0.6-5.7 s): most for RL "
    "run 2, the slowest controller in light traffic. Likely reason, not tested: at the "
    "signals ahead of the emergency vehicle, the priority layer replaces the controller's own "
    "decisions with a long Woodland green, which helps most where those decisions are worst.",
    "**Limits of these tests:** one closure location; an event of placeholder size; light "
    "traffic that is hypothetical (every flow x 0.2), not calibrated; emergency vehicles that "
    "obey the signals while nobody pulls over for them (pessimistic for the vehicles); and "
    "the base peak itself over capacity (decision D8).",
)
README_SOURCE = ("results/m5_stress/summary.csv", "scripts/m5_stress_tests.py")


def build_scenario_files() -> bool:
    """Write the four scenario files; return True if the event size is a placeholder."""
    spec = read_event_spec(EVENT_SPEC)
    write_event_routes(DELAND_NET, PEAK_ROUTES, OSM_SNAPSHOT, spec, EVENT_ROUTES)
    write_incident(DELAND_NET, INCIDENT_FILE)
    write_emergency_routes(DELAND_NET, EMERGENCY_ROUTES)
    write_scaled_routes(PEAK_ROUTES, LIGHT_DEMAND_SCALE, LIGHT_ROUTES)
    return spec.is_placeholder


def main() -> int:
    """Run the stress tests; return a process exit code."""
    parser = argparse.ArgumentParser(description="Run the M5 stress tests.")
    parser.add_argument("--report-only", action="store_true", help="Rebuild reports from CSVs.")
    parser.add_argument("--quick", action="store_true", help="One run, one seed (for CI).")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()

    print("OmniFlow M5: stress tests")
    placeholder = build_scenario_files()
    print(f"  Scenarios     : {INCIDENT_FILE.parent.relative_to(REPO_ROOT).as_posix()}/"
          f"{' (event size is a PLACEHOLDER)' if placeholder else ''}")  # fmt: skip
    design = build_baseline_plans(DELAND_NET, PEAK_ROUTES, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
    lanes, watches = queue_lanes(design.timings), signal_watches(design)
    raw = RESULTS_DIR / "raw" / "m5_stress"
    factories = controller_factories(DELAND_NET, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
    baselines = list(CONTROLLER_NAMES)
    selection = read_selection(M4_RESULTS_DIR / "selected_checkpoints.csv", REPO_ROOT)
    rl_names = [f"rl-run{run}" for run in sorted(selection)]
    for run, (checkpoint, _) in selection.items():
        factories[f"rl-run{run}"] = policy_factory(DELAND_NET, checkpoint.path, f"rl-run{run}")
    controllers = baselines + rl_names

    def priority(name: str) -> functools.partial:
        return functools.partial(make_with_priority, factories[name], DELAND_NET)

    if args.quick:
        # The light emergency scenario: fast, and it loads the light demand and
        # the emergency vehicles together.
        scenario, name, seed = EMERGENCY_LIGHT, "fixed-time+priority", TEST_SEEDS[0]
        job = Job(scenario, name, priority("fixed-time"), seed, raw / "quick", lanes, watches)
        [result] = run_jobs([job], workers=1)
        tripinfo = raw / "quick" / f"tripinfo_{scenario.name}_{name}_seed{seed}.xml"
        delays = emergency_delays(tripinfo)
        print(f"  {scenario.name}, {name}, seed {seed}: delay {result.mean_delay_s} s, "
              f"{len(delays)} emergency vehicles, their mean delay "
              f"{sum(delays) / max(1, len(delays)):.1f} s")  # fmt: skip
        committed = M5_RESULTS_DIR / "runs.csv"
        if committed.exists():
            key = (scenario.name, name, seed)
            same = [
                r for r in read_runs_csv(committed) if (r.scenario, r.controller, r.seed) == key
            ]
            if same and same[0].cohort != result.cohort:
                print(f"  FAIL: {result.cohort} vehicles, committed run had {same[0].cohort}")
                return 1
            if same:
                print(f"  (committed run: delay {same[0].mean_delay_s} s)")
        if len(delays) != 6:
            print("  FAIL: expected 6 emergency vehicles")
            return 1
        print("  Quick check passed.")
        return 0

    runs_csv, emergency_csv = M5_RESULTS_DIR / "runs.csv", M5_RESULTS_DIR / "emergency_vehicles.csv"
    event_csv = M5_RESULTS_DIR / "event_vehicles.csv"
    if not args.report_only:
        jobs = [
            Job(scenario, name, factories[name], seed, raw / scenario.name, lanes, watches)
            for scenario in (INCIDENT, EVENT, EMERGENCY, LIGHT, EMERGENCY_LIGHT)
            for seed in TEST_SEEDS
            for name in controllers
        ]
        jobs += [
            Job(scenario, name + PRIORITY, priority(name), seed, raw / scenario.name, lanes,
                watches)
            for scenario in EMERGENCY_SCENARIOS
            for seed in TEST_SEEDS
            for name in controllers
        ]  # fmt: skip
        print(f"  Running       : {len(jobs)} simulations on {args.workers} workers ...")
        runs = run_jobs(jobs, args.workers)
        M5_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        write_runs_csv(runs, runs_csv)
        rows = []
        for r in runs:
            if r.scenario in {s.name for s in EMERGENCY_SCENARIOS}:
                tripinfo = (
                    raw / r.scenario / f"tripinfo_{r.scenario}_{r.controller}_seed{r.seed}.xml"
                )
                rows.append(emergency_row(r.scenario, r.controller, r.seed,
                                          emergency_trips(tripinfo)))  # fmt: skip
        write_emergency_csv(rows, emergency_csv)
    if not args.report_only or not event_csv.exists():
        # The event split is read from the raw tripinfo files, so it can also be added
        # to results made before it existed (results/raw/ must still hold them).
        write_event_csv([event_split_row(raw / "event" / f"tripinfo_event_{c}_seed{s}.xml", c, s)
                         for c in controllers for s in TEST_SEEDS], event_csv)  # fmt: skip

    stress_runs = read_runs_csv(runs_csv)
    emergency = read_emergency_csv(emergency_csv)
    event = read_event_csv(event_csv)
    for scenario in {r.scenario for r in stress_runs}:
        for seed in TEST_SEEDS:
            cohorts = {r.cohort for r in stress_runs if r.scenario == scenario and r.seed == seed}
            if len(cohorts) != 1:
                print(f"  FAIL: {scenario} seed {seed} has different vehicle sets: {cohorts}")
                return 1
    # Every run in one list: the M3 and M4 test runs are the "peak" scenario.
    runs = (read_runs_csv(M3_RESULTS_DIR / "runs.csv") + read_runs_csv(M4_RESULTS_DIR / "runs.csv")
            + stress_runs)  # fmt: skip
    names = {i.name: controllers for i in INFOS}
    for scenario in EMERGENCY_SCENARIOS:
        names[scenario.name] = controllers + [c + PRIORITY for c in controllers]
    tables = scenario_tables(runs, [i.name for i in INFOS], names)
    write_scenario_summary_csv(tables, M5_RESULTS_DIR / "summary.csv")
    plot_scenario_delays(tables, INFOS, controllers, M5_RESULTS_DIR / "stress_delay.png")
    emergency_infos = [i for i in INFOS if i.name in {s.name for s in EMERGENCY_SCENARIOS}]
    plot_emergency(emergency, emergency_infos, controllers, M5_RESULTS_DIR / "emergency.png")
    inputs = {
        p.relative_to(REPO_ROOT).as_posix(): fingerprint(p)
        for p in (DELAND_NET, PEAK_ROUTES, INCIDENT_FILE, EVENT_ROUTES, EMERGENCY_ROUTES,
                  LIGHT_ROUTES, EVENT_SPEC, *(c.path for c, _ in selection.values()))
    }  # fmt: skip
    summary = render_stress_summary(
        runs=runs, tables=tables, infos=INFOS, controllers=controllers, rl_names=rl_names,
        baselines=baselines, emergency=emergency,
        emergency_scenarios=[s.name for s in EMERGENCY_SCENARIOS], placeholder_event=placeholder,
        notes=NOTES, inputs=inputs, sumo_version=sumo_version(), event=event,
    )  # fmt: skip
    (M5_RESULTS_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    readme = REPO_ROOT / "README.md"
    block = stress_table_markdown(M5_RESULTS_DIR / "summary.csv", [i.name for i in INFOS],
                                  *README_SOURCE)  # fmt: skip
    readme.write_text(replace_block(readme.read_text(encoding="utf-8"), "m5-results", block),
                      encoding="utf-8", newline="\n")  # fmt: skip
    print(f"  Reports       : {M5_RESULTS_DIR.relative_to(REPO_ROOT).as_posix()}/ and README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
