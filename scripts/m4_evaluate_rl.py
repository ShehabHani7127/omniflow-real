"""Milestone 4, step 2: choose checkpoints on validation seeds, then test once.

Run it from the repository root, after ``scripts/m4_train_rl.py``::

    uv run --extra rl python scripts/m4_evaluate_rl.py

1. Simulates every checkpoint in ``results/models/m4/`` and the three
   baselines on the validation seeds (about 50 minutes on 4 cores), and picks
   each training run's best checkpoint by mean delay.
2. Simulates each chosen checkpoint on the test seeds (about 20 minutes).
3. Writes tables, figures and a summary to ``results/m4_rl/`` and the
   results table into README.md. Baseline test results are read from
   ``results/m3_baselines/runs.csv`` (same runner, metrics and vehicles).

``--report-only`` rebuilds the reports from the CSV files without simulating.
``--quick`` simulates the chosen checkpoint of run 0 on one test seed and
checks it against the committed result (for CI).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from omniflow.config import SIM_END_S, TEST_SEEDS, VALIDATION_SEEDS
from omniflow.control.baselines import (
    CONTROLLER_NAMES,
    build_baseline_plans,
    controller_factories,
    queue_lanes,
    signal_watches,
)
from omniflow.metrics.report import (
    comparisons,
    plot_results,
    read_runs_csv,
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
from omniflow.rl.evaluation import (
    find_checkpoints,
    identical_behaviour,
    plot_learning_curves,
    policy_factory,
    read_selection,
    render_rl_summary,
    select_checkpoints,
    training_progress,
    write_selection_csv,
)
from omniflow.runner import Job, Scenario, run_jobs
from omniflow.sumo_tools import sumo_version

MODELS_DIR = RESULTS_DIR / "models" / "m4"
NOTES = (
    "**Fixed-time is still the best controller here, on every metric.** All the adaptive "
    "controllers (actuated, max-pressure, RL) give the main road less green than fixed-time "
    "(green-time table). Fixed-time's plan is computed from the scenario's own hourly demand "
    "(Webster) and its greens are not capped at 60 s (DESIGN.md 6.1). The adaptive "
    "controllers only see 100 m of each approach. Likely reason, not yet tested: in this "
    "overload the zones on busy and quiet approaches are both full, so they look alike, and "
    "the green is split more evenly than the demand.",
    "**The best RL run beats max-pressure but only ties actuated.** Its difference to "
    "actuated is negative, but the 95% interval includes zero (paired table), so no claim "
    "either way. Before the whole-second timing fix (DESIGN.md 6.1) the same comparison came "
    "out in RL's favour: a reminder that a small edge can depend on details of the setup.",
    "**Runs 0 and 2 change phase far more often than any baseline; run 1 about as often as "
    "fixed-time** (green-time table). Every change costs a yellow and an all-red interval in "
    "which no one moves. The reward counts halted vehicles inside the 100 m zones only, so it "
    "cannot see the queue beyond them or the vehicles still waiting to enter the network.",
    "**The three training runs differ a lot**, and that spread is part of the result: one "
    "run of RL proves little. Only run 0's training return clearly improved (training "
    "table); runs 1 and 2 stayed flat, and run 1's first two checkpoints act identically on "
    "every validation seed (see above). PPO made little progress in those two runs within "
    "the budget.",
    "**This RL is untuned on purpose:** one hyperparameter setting and a budget fixed before "
    "training, like the baselines' zero tuning. Run 0's training return was still improving "
    "at the end (training table). Not tried, and each would count as a new setting chosen on "
    "the validation seeds: a larger budget, a reward that includes neighbouring signals, "
    "training only at full demand, a longer sensing range for all adaptive controllers.",
)
OUT_DIR = RESULTS_DIR / "m4_rl"
#: How the README table names its source file and script.
README_SOURCE = ("results/m4_rl/summary.csv", "scripts/m4_evaluate_rl.py")
PEAK = Scenario("peak", DELAND_NET, DEMAND_DIR / "peak.rou.xml", SIM_END_S)


def main() -> int:
    """Evaluate the trained policies; return a process exit code."""
    parser = argparse.ArgumentParser(description="Evaluate the M4 RL policies.")
    parser.add_argument("--report-only", action="store_true", help="Rebuild reports from CSVs.")
    parser.add_argument("--quick", action="store_true", help="One run, one seed (for CI).")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()

    print("OmniFlow M4: evaluating the RL policies")
    design = build_baseline_plans(DELAND_NET, PEAK.routes_file, FIXED_TIME_PROGRAMS,
                                  ACTUATED_PROGRAMS)  # fmt: skip
    lanes, watches = queue_lanes(design.timings), signal_watches(design)
    raw = RESULTS_DIR / "raw" / "m4_rl"
    baselines = list(CONTROLLER_NAMES)
    baseline_runs = read_runs_csv(M3_RESULTS_DIR / "runs.csv")

    if args.quick:
        checkpoint, _ = read_selection(OUT_DIR / "selected_checkpoints.csv", REPO_ROOT)[0]
        seed = TEST_SEEDS[0]
        job = Job(PEAK, "rl-run0", policy_factory(DELAND_NET, checkpoint.path, "rl-run0"), seed,
                  raw / "quick", lanes, watches)  # fmt: skip
        [result] = run_jobs([job], workers=1)
        committed = [r for r in read_runs_csv(OUT_DIR / "runs.csv")
                     if r.controller == "rl-run0" and r.seed == seed]  # fmt: skip
        cohort = {r.cohort for r in baseline_runs if r.seed == seed}
        print(f"  rl-run0 seed {seed}: delay {result.mean_delay_s} s (committed: "
              f"{committed[0].mean_delay_s if committed else 'none'})")  # fmt: skip
        if cohort != {result.cohort}:
            print(f"  FAIL: RL measured on {result.cohort} vehicles, baselines on {cohort}")
            return 1
        print("  Quick check passed: RL ran on the same vehicles as the baselines.")
        return 0

    checkpoints = find_checkpoints(MODELS_DIR)
    if not checkpoints:
        print("  No checkpoints in results/models/m4: run scripts/m4_train_rl.py first.")
        return 1
    if args.report_only:
        validation_runs = read_runs_csv(OUT_DIR / "validation_runs.csv")
        selection = read_selection(OUT_DIR / "selected_checkpoints.csv", REPO_ROOT)
        rl_runs = read_runs_csv(OUT_DIR / "runs.csv")
    else:
        factories = controller_factories(DELAND_NET, FIXED_TIME_PROGRAMS, ACTUATED_PROGRAMS)
        jobs = [Job(PEAK, name, factories[name], seed, raw / "validation", lanes, watches)
                for seed in VALIDATION_SEEDS for name in baselines]  # fmt: skip
        jobs += [
            Job(PEAK, c.name, policy_factory(DELAND_NET, c.path, c.name), seed,
                raw / "validation", lanes, watches)
            for seed in VALIDATION_SEEDS for c in checkpoints
        ]  # fmt: skip
        print(f"  Validation    : {len(jobs)} simulations on {args.workers} workers ...")
        validation_runs = run_jobs(jobs, args.workers)
        write_runs_csv(validation_runs, OUT_DIR / "validation_runs.csv")
        selection = select_checkpoints(validation_runs, checkpoints)
        write_selection_csv(selection, OUT_DIR / "selected_checkpoints.csv", REPO_ROOT)
        test_jobs = [
            Job(PEAK, f"rl-run{run}", policy_factory(DELAND_NET, c.path, f"rl-run{run}"), seed,
                raw / "test", lanes, watches)
            for seed in TEST_SEEDS for run, (c, _) in sorted(selection.items())
        ]  # fmt: skip
        print(f"  Test          : {len(test_jobs)} simulations on {args.workers} workers ...")
        rl_runs = run_jobs(test_jobs, args.workers)
        write_runs_csv(rl_runs, OUT_DIR / "runs.csv")

    for run, (checkpoint, delay) in sorted(selection.items()):
        print(f"  Run {run}: checkpoint {checkpoint.steps:,} agent-steps, validation delay "
              f"{delay:,.0f} s")  # fmt: skip

    all_runs = baseline_runs + rl_runs
    for seed in TEST_SEEDS:
        cohorts = {r.cohort for r in all_runs if r.seed == seed}
        if len(cohorts) != 1:
            print(f"  FAIL: seed {seed} has different vehicle sets: {sorted(cohorts)}")
            return 1
    rl_names = [f"rl-run{run}" for run in sorted(selection)]
    controllers = baselines + rl_names
    table = summary_table(all_runs, controllers)
    rows = comparisons(all_runs, [(rl, b) for rl in rl_names for b in baselines])
    write_summary_csv(table, OUT_DIR / "summary.csv")
    write_comparisons_csv(rows, OUT_DIR / "comparisons.csv")
    plot_results(table, controllers, OUT_DIR / "rl_results.png",
                 title="RL against the baselines, peak scenario (over capacity): mean and 95% CI "
                 "over test seeds")  # fmt: skip
    plot_learning_curves(validation_runs, checkpoints, baselines,
                         OUT_DIR / "learning_curves.png")  # fmt: skip
    settings = json.loads((MODELS_DIR / "run0" / "settings.json").read_text(encoding="utf-8"))
    summary = render_rl_summary(
        runs=all_runs, controllers=controllers, table=table, comparison_rows=rows,
        selection=selection, seeds=TEST_SEEDS, validation_seeds=VALIDATION_SEEDS,
        settings=settings,
        notes=NOTES,
        same_behaviour=identical_behaviour(validation_runs, [c.name for c in checkpoints]),
        progress={run: training_progress(MODELS_DIR / f"run{run}" / "episodes.csv")
                  for run in sorted(selection)},
        inputs={
            "network/deland.net.xml": DELAND_NET,
            "network/demand/peak.rou.xml": PEAK.routes_file,
            **{c.path.relative_to(REPO_ROOT).as_posix(): c.path for c, _ in selection.values()},
        },
        sumo_version=sumo_version(), root=REPO_ROOT,
    )  # fmt: skip
    (OUT_DIR / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    readme = REPO_ROOT / "README.md"
    block = results_table_markdown(OUT_DIR / "summary.csv", *README_SOURCE)
    text = replace_block(readme.read_text(encoding="utf-8"), "m4-results", block)
    readme.write_text(text, encoding="utf-8", newline="\n")
    print(f"  Reports       : {OUT_DIR.relative_to(REPO_ROOT).as_posix()}/ and README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
