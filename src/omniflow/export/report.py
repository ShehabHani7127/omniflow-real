"""Build ``REPORT.md``, the research-style report (M7).

Every number in the report is read from the committed result tables when the
report is built; none is typed by hand. The written findings ("fixed-time is
best at the peak", "max-pressure is best in light traffic", ...) are checked
against the same tables: if a rerun changes a finding, ``build_report`` stops
with a ``FindingChangedError`` error that names the claim, instead of printing a
sentence the data no longer supports. The fix is then to rewrite that part of
the report, never to edit the numbers.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from omniflow.config import ANALYSIS_S, COOLDOWN_S, TEST_SEEDS, VALIDATION_SEEDS, WARMUP_S
from omniflow.control.priority import MAX_PREEMPT_S, PREEMPT_DISTANCE_M
from omniflow.control.sensing import SENSING_RANGE_M
from omniflow.control.signal_plan import (
    CORRIDOR_SIGNALS,
    MAX_CYCLE_S,
    MAX_GREEN_S,
    MIN_CYCLE_S,
    MIN_GREEN_S,
    SATURATION_FLOW,
)
from omniflow.export.dashboard import build_export
from omniflow.metrics.report import fingerprint
from omniflow.metrics.stats import MeanCI, mean_ci, paired_difference_ci
from omniflow.network.area import DELAND_STUDY_AREA
from omniflow.paths import REPO_ROOT, RESULTS_DIR
from omniflow.rl.core import DECISION_INTERVAL_S, OBS_SIZE
from omniflow.stress.report import PRIORITY
from omniflow.stress.scenarios import LIGHT_DEMAND_SCALE
from omniflow.sumo_tools import sumo_version

BASELINES = ("fixed-time", "actuated", "max-pressure")
RL_RUNS = ("rl-run0", "rl-run1", "rl-run2")
CONTROLLERS = (*BASELINES, *RL_RUNS)
OVERLOAD_SCENARIOS = ("peak", "incident", "event", "emergency")


class FindingChangedError(RuntimeError):
    """A finding written in the report is no longer true for the result tables."""


def require(condition: bool, claim: str) -> None:
    """Stop the build if a written claim does not hold.

    Raises:
        FindingChangedError: If ``condition`` is false.
    """
    if not condition:
        raise FindingChangedError(
            f"The report claims: {claim!r}, but the results no longer show it. "
            "Rewrite that part of src/omniflow/export/report.py."
        )


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _s(x: float, digits: int = 0) -> str:
    """A number with thousands separators."""
    return f"{x:,.{digits}f}"


def _ci(ci: MeanCI, digits: int = 0) -> str:
    return f"{_s(ci.mean, digits)} ± {_s(ci.half_width, digits)}"


def _interval(ci: MeanCI, digits: int = 0) -> str:
    return f"{_s(ci.mean, digits)} [{_s(ci.low, digits)}, {_s(ci.high, digits)}]"


def _pct(x: float) -> str:
    return f"{x:.0%}"


class ReportData:
    """Everything the report needs, read once from the committed files."""

    def __init__(self) -> None:
        """Read the result tables."""
        export = build_export()
        self.export = export
        self.status = export["data_status"]
        self.values: dict[tuple[str, str, str], list[float]] = {}
        self.seeds: dict[tuple[str, str], list[int]] = {}
        for r in export["results"]:
            self.values[(r["scenario"], r["controller"], r["metric"])] = r["per_seed"]
            self.seeds[(r["scenario"], r["controller"])] = r["seeds"]
        self.comparisons = {(c["a"], c["b"], c["metric"]): c for c in export["comparisons"]}
        self.signals = _read_csv(RESULTS_DIR / "m1_network" / "signals.csv")
        self.calibration = _read_csv(RESULTS_DIR / "m2_demand" / "calibration.csv")
        self.plans = _read_csv(RESULTS_DIR / "m3_baselines" / "signal_plans.csv")
        self.peak_runs = _read_csv(RESULTS_DIR / "m3_baselines" / "runs.csv")
        self.checkpoints = _read_csv(RESULTS_DIR / "m4_rl" / "selected_checkpoints.csv")
        self.emergency = _read_csv(RESULTS_DIR / "m5_stress" / "emergency_vehicles.csv")
        self.event = _read_csv(RESULTS_DIR / "m5_stress" / "event_vehicles.csv")
        self.synthetic = _read_csv(RESULTS_DIR / "m6_vision" / "synthetic_check.csv")
        self.osm_meta = json.loads(
            next((REPO_ROOT / "data" / "osm").glob("*.meta.json")).read_text(encoding="utf-8")
        )
        run0 = RESULTS_DIR / "models" / "m4" / "run0"
        self.rl_settings = json.loads((run0 / "settings.json").read_text(encoding="utf-8"))
        self.checkpoint_steps = sorted(
            int(f.stem.removeprefix("checkpoint_")) for f in run0.glob("checkpoint_*.zip")
        )
        demand = (REPO_ROOT / "network" / "demand" / "peak.rou.xml").read_text(encoding="utf-8")
        rates = [float(x) for x in re.findall(r'period="exp\(([0-9.eE+-]+)\)"', demand)]
        self.demand_flows = len(rates)
        self.demand_veh_h = 3600 * sum(rates)

    def ci(self, scenario: str, controller: str, metric: str = "mean_delay_s") -> MeanCI:
        """Mean and 95% CI over seeds."""
        return mean_ci(self.values[(scenario, controller, metric)])

    def paired(self, scenario_a: str, a: str, scenario_b: str, b: str,
               metric: str = "mean_delay_s") -> MeanCI:  # fmt: skip
        """Paired difference (A minus B) over the same seeds."""
        require(self.seeds[(scenario_a, a)] == self.seeds[(scenario_b, b)], "same seeds")
        return paired_difference_ci(self.values[(scenario_a, a, metric)],
                                    self.values[(scenario_b, b, metric)])  # fmt: skip

    def best(self, scenario: str) -> str:
        """The controller (without priority) with the lowest mean delay."""
        return min(CONTROLLERS, key=lambda c: self.ci(scenario, c).mean)

    def ev_delays(self, scenario: str, controller: str) -> list[float]:
        """Mean emergency-vehicle delay per seed (seed order)."""
        key = (scenario, controller)
        rows = [r for r in self.emergency if (r["scenario"], r["controller"]) == key]
        return [float(r["mean_delay_s"]) for r in sorted(rows, key=lambda r: int(r["seed"]))]


def _verdict(diff: MeanCI, a: str, b: str) -> str:
    if not diff.excludes_zero:
        return "no clear difference"
    return f"{a} better" if diff.mean < 0 else f"{b} better"


def _abstract(d: ReportData) -> list[str]:
    ft, ac, mp = (d.ci("peak", c) for c in BASELINES)
    rl0 = d.ci("peak", "rl-run0")
    best_rl = min(RL_RUNS, key=lambda c: d.ci("peak", c).mean)
    require(d.best("peak") == "fixed-time", "fixed-time has the lowest delay at the peak")
    require(best_rl == "rl-run0", "RL run 0 is the best RL run at the peak")
    rl_ac = d.comparisons[("rl-run0", "actuated", "mean_delay_s")]
    rl_mp = d.comparisons[("rl-run0", "max-pressure", "mean_delay_s")]
    require(rl_ac["verdict"] == "no clear difference", "RL run 0 ties actuated at the peak")
    require(rl_mp["verdict"] == "rl-run0 better", "RL run 0 beats max-pressure at the peak")
    finished = 1 - d.ci("peak", "fixed-time", "incomplete_share").mean
    lmp, lft, lac = (d.ci("light", c) for c in ("max-pressure", "fixed-time", "actuated"))
    require(d.best("light") == "max-pressure", "max-pressure is best in light traffic")
    return [
        "## Abstract",
        "",
        "This report compares traffic signal controllers on a SUMO digital twin of downtown "
        f"DeLand, Florida ({len(d.signals)} signalised intersections on the Woodland Blvd / US "
        "17-92 corridor and the New York Ave / SR 44 crossing). Fixed-time (Webster with a "
        "green wave), actuated, max-pressure and multi-agent reinforcement learning (PPO with "
        "one shared policy, three independent training runs) are run under one protocol: the "
        "same scenarios, the same 10 test seeds, the same simulation length, the same phases "
        "and safety intervals, and one metrics module. The demand is built from FDOT counts "
        "but **could not be calibrated**: at the FDOT design-hour volume the simulated network "
        "is over capacity, and even under the best controller only "
        f"{_pct(finished)} of the vehicles scheduled in the analysis hour finish their trip. "
        "In that overload, fixed-time control has the lowest average delay per vehicle "
        f"({_ci(ft)} s, mean ± 95% CI), ahead of actuated ({_ci(ac)} s), the best RL run "
        f"({_ci(rl0)} s) and max-pressure ({_ci(mp)} s). The best RL run beats max-pressure "
        "and cannot be told apart from actuated; no RL run beats fixed-time. In a "
        f"hypothetical light-traffic hour (every flow x {LIGHT_DEMAND_SCALE}), the ranking "
        f"reverses: max-pressure is best ({_ci(lmp)} s, against {_ci(lft)} s for fixed-time "
        f"and {_ci(lac)} s for actuated). A video-counting tool (YOLO + ByteTrack) for the "
        "missing turning-movement counts is built and checked against simulated ground "
        "truth; its accuracy on real DeLand video is not measured yet. All results are "
        "reproducible from the repository.",
        "",
    ]


def _status_box(d: ReportData) -> list[str]:
    lines = [
        "> **Read this first.**",
        ">",
        *(f"> * {w}" for w in d.export["warnings"]),
    ]
    return [*lines, ""]


def _introduction() -> list[str]:
    return [
        "## 1. Introduction",
        "",
        "Reinforcement learning (RL) for traffic signals is often reported to beat "
        "conventional control, but such comparisons are easy to tilt: a weak fixed-time "
        "plan, different sensing for different controllers, tuning on the test seeds, or a "
        "single lucky training run. This project asks a narrower question, with the "
        "comparison held fair by construction:",
        "",
        "> On a model of downtown DeLand's main corridor, does a multi-agent RL controller "
        "reduce vehicle delay compared with realistic fixed-time and actuated control, when "
        "all of them work under the same rules and are tested on the same traffic?",
        "",
        "Contributions: (1) an open, reproducible digital twin of the corridor built from "
        "OpenStreetMap and FDOT data; (2) a comparison protocol in which controllers differ "
        "only in when a green phase ends; (3) an honest negative result for RL in overload, "
        "with its likely causes; (4) stress tests that show the ranking depends on the "
        "traffic level; (5) a video-counting tool to collect the counts the calibration "
        "lacks.",
        "",
    ]


def _network(d: ReportData) -> list[str]:
    box = DELAND_STUDY_AREA
    approaches = defaultdict(int)
    for s in d.signals:
        approaches[int(s["approaches"])] += 1
    return [
        "## 2. Study area and road network",
        "",
        f"The study area is the box from longitude {box.west} to {box.east} and latitude "
        f"{box.south} to {box.north}: Woodland Blvd from Plymouth Ave to Voorhis Ave, and New "
        "York Ave around its crossing with Woodland. The network is built by netconvert "
        "(SUMO's converter) from a frozen OpenStreetMap snapshot (downloaded "
        f"{d.osm_meta['downloaded_at_utc'][:10]}, SHA-256 "
        f"`{d.osm_meta['sha256_uncompressed'][:16]}`), clipped to the box, with every option "
        "and patch justified in `DESIGN.md` section 4. The rebuild is byte-identical on "
        "Windows, macOS and Linux (checked in CI).",
        "",
        f"It has {len(d.signals)} traffic signals ("
        + ", ".join(f"{n} with {a} approaches" for a, n in sorted(approaches.items(),
                                                                    reverse=True))
        + "). OpenStreetMap allows only straight-on movements at Woodland Blvd & New York "
        "Ave, so the model has no turns there; this and the lane layout are field-check items "
        "(`results/m1_network/field_checklist.md`). Map: `results/m1_network/network_map.png`.",
        "",
    ]  # fmt: skip


def _demand(d: ReportData) -> list[str]:
    fit = [r for r in d.calibration if r["holdout"] == "no"]
    held = [r for r in d.calibration if r["holdout"] == "yes"]
    ratios = sorted(float(r["simulated_veh_h"]) / float(r["target_veh_h"]) for r in d.calibration)
    median_ratio = ratios[len(ratios) // 2]
    require(median_ratio < 0.9, "simulated volumes fall well short of the FDOT targets")
    st = d.status
    return [
        "## 3. Traffic demand and calibration",
        "",
        "Targets are FDOT counts (Florida Traffic Online): for each count station, the "
        "annual average daily traffic times FDOT's K factor (the share in the 30th highest "
        "hour), split evenly by direction. Routes come from SUMO's randomTrips and duarouter; "
        "routeSampler picks the routes whose combination matches the station targets, and "
        f"each chosen route becomes a random (Poisson) flow: {_s(d.demand_flows)} flows, "
        f"{_s(d.demand_veh_h)} vehicles per hour in total. Every fifth matched station (by "
        "station number) is held out, to check the result on data not used to fit it.",
        "",
        "**The calibration target was not met.** The GEH statistic (the usual "
        "traffic-model fit measure; below 5 is good) is below 5 at "
        f"{st['calibration_locations_geh_below_5']} of {st['calibration_locations']} "
        f"calibration locations and {st['holdout_locations_geh_below_5']} of "
        f"{st['holdout_locations']} hold-out locations; the median location carries "
        f"{_pct(median_ratio)} of its target volume ({len(fit)} + {len(held)} locations, "
        "provisional Webster timing, validation seeds). The network cannot carry the design-"
        "hour demand: queues spill back to the entry points and many vehicles never enter. "
        "The demand was **not** scaled down to make the numbers fit, because no data says by "
        "how much (`DESIGN.md` 5.4). The owner chose to run the experiments on this "
        "over-capacity scenario, clearly labelled, while turning-movement counts are "
        "collected (decision D8). Details: `results/m2_demand/summary.md`.",
        "",
    ]


def _controllers(d: ReportData) -> list[str]:
    cycles = [float(p["cycle_s"]) for p in d.plans]
    coordinated = sorted({float(p["cycle_s"]) for p in d.plans if p["coordinated"] == "yes"})
    ppo = d.rl_settings["ppo"]
    lo, hi = d.rl_settings["demand_scale_range"]
    chosen = ", ".join(f"run {c['run']} at {int(c['agent_steps']):,} agent-steps"
                       for c in d.checkpoints)  # fmt: skip
    return [
        "## 4. Signal controllers",
        "",
        "### 4.1 The same rules for every controller",
        "",
        "All controllers use the same phases (netconvert's green phases and order), the same "
        "yellow (ITE formula, whole seconds, at least 3 s) and all-red (ITE clearance) after "
        f"every green, a minimum green of {MIN_GREEN_S:.0f} s, and the same simulator, "
        "runner and metrics. They differ only in **when a green phase ends**. Adaptive "
        f"controllers (max-pressure and RL) see the same {SENSING_RANGE_M:.0f} m sensing "
        f"zones on every approach, and actuated, max-pressure and RL cannot hold a green "
        f"longer than {MAX_GREEN_S:.0f} s.",
        "",
        "### 4.2 Fixed-time",
        "",
        f"Webster's cycle and splits from the scenario's own demand (saturation flow "
        f"{SATURATION_FLOW:.0f} vehicles per hour of green per lane, cycle {MIN_CYCLE_S:.0f}-"
        f"{MAX_CYCLE_S:.0f} s; the plans use {min(cycles):.0f}-{max(cycles):.0f} s), with a "
        "green wave "
        f"on {len(CORRIDOR_SIGNALS)} corridor signals (common cycle "
        + ", ".join(f"{c:.0f} s" for c in coordinated)
        + ", offsets for southbound travel at the speed limit). Its greens are not capped at "
        f"{MAX_GREEN_S:.0f} s. It gets no tuning on the validation seeds; neither does any "
        "other baseline.",
        "",
        "### 4.3 Actuated",
        "",
        f"SUMO's actuated control: each green lasts {MIN_GREEN_S:.0f}-{MAX_GREEN_S:.0f} s and "
        "is extended while detectors keep seeing vehicles; no coordination.",
        "",
        "### 4.4 Max-pressure",
        "",
        f"Every {DECISION_INTERVAL_S} s after the minimum green, the phase with the highest "
        "pressure (vehicles waiting upstream minus vehicles downstream, counted in the "
        f"{SENSING_RANGE_M:.0f} m zones) gets the green; a change is forced at the maximum "
        "green (Varaiya 2013).",
        "",
        "### 4.5 Multi-agent reinforcement learning",
        "",
        f"One agent per signal, all sharing one policy network (PPO, Stable-Baselines3). Every "
        f"{DECISION_INTERVAL_S} s an agent keeps its green or switches to the next phase. It "
        f"observes {OBS_SIZE} numbers about its approaches (queues and densities in the same "
        f"{SENSING_RANGE_M:.0f} m zones, described relative to the current phase, plus the "
        "time in the current green and how full the roads ahead are). The reward is minus "
        "the number of halted vehicles in its incoming zones. Budget: "
        f"{d.rl_settings['budget_agent_steps']:,} agent-steps per run, three runs with "
        "different seeds, one "
        f"hyperparameter setting (learning rate {ppo['learning_rate']}, discount "
        f"{ppo['gamma']}, two hidden layers of {ppo['net_arch'][0]}), training demand scaled "
        f"at random between {lo} and {hi} per episode. Checkpoints at "
        + ", ".join(f"{s / d.rl_settings['budget_agent_steps']:.0%}" for s in d.checkpoint_steps)
        + " of the budget; the one with the lowest mean delay on the validation seeds is "
        f"tested: {chosen}.",
        "",
    ]  # fmt: skip


def _protocol(d: ReportData) -> list[str]:
    cohorts = [int(r["cohort"]) for r in d.peak_runs if r["controller"] == "fixed-time"]
    return [
        "## 5. Experimental protocol",
        "",
        "* **Scenarios** (all as files, so every controller faces exactly the same traffic): "
        "peak (the over-capacity design hour); incident (Woodland Blvd southbound closed "
        "south of New York Ave for 20 minutes); event (extra trips leaving the Stetson "
        "campus; **placeholder size**); emergency (six emergency vehicles along Woodland "
        f"Blvd); light (every flow x {LIGHT_DEMAND_SCALE}, hypothetical); emergency-light.",
        f"* **Simulation length:** {WARMUP_S // 60} min warm-up, {ANALYSIS_S // 60} min "
        f"analysis hour (16:30-17:30), {COOLDOWN_S // 60} min cool-down, for every run.",
        f"* **Seeds:** test seeds {TEST_SEEDS[0]}-{TEST_SEEDS[-1]} (used once, for the "
        f"tables below), validation seeds {VALIDATION_SEEDS[0]}-{VALIDATION_SEEDS[-1]} (RL "
        "checkpoint choice, light-level choice), training seeds from 1000.",
        "* **Who is measured:** every vehicle scheduled to depart in the analysis hour "
        f"({_s(min(cohorts))}-{_s(max(cohorts))} per seed at the peak, identical for every "
        "controller on the same seed), including vehicles that never entered the network.",
        "* **Primary metric:** average delay per vehicle = time lost against free-flow "
        "driving + time waiting to enter. Also: queue per signal lane, throughput, CO2 "
        "(comparisons only), teleports, unfinished share, phase changes, main-road green.",
        "* **Statistics:** mean and 95% Student-t interval over the 10 seeds; controllers "
        "compared by paired differences on the same seeds; a difference counts only if its "
        "interval excludes zero.",
        "",
    ]


def _peak_results(d: ReportData) -> list[str]:
    lines = [
        "## 6. Results",
        "",
        "### 6.1 Peak (over capacity)",
        "",
        "| Controller | Delay per vehicle (s) | Queue per signal lane (veh) | Throughput (veh/h) "
        "| Not finished or never entered | Teleports per run | Phase changes per signal-hour "
        "| Main-road green share |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in CONTROLLERS:
        lines.append(
            f"| {c} | {_ci(d.ci('peak', c))} | {_ci(d.ci('peak', c, 'mean_queue_veh'), 2)} | "
            f"{_ci(d.ci('peak', c, 'throughput_veh_h'))} | "
            f"{_pct(d.ci('peak', c, 'incomplete_share').mean)} | "
            f"{_s(d.ci('peak', c, 'teleports').mean)} | "
            f"{_s(d.ci('peak', c, 'phase_changes_per_hour').mean)} | "
            f"{_pct(d.ci('peak', c, 'main_green_share').mean)} |"
        )
    lines += [
        "",
        "Mean ± 95% CI over the 10 test seeds (shares and counts: means).",
        "",
        "Paired differences in delay (A minus B, seconds, same seeds):",
        "",
        "| A | B | Mean difference [95% interval] | Verdict |",
        "|---|---|---|---|",
    ]
    pairs = [("actuated", "fixed-time"), ("max-pressure", "fixed-time"),
             ("max-pressure", "actuated"),
             *((rl, b) for rl in RL_RUNS for b in BASELINES)]  # fmt: skip
    for a, b in pairs:
        c = d.comparisons[(a, b, "mean_delay_s")]
        diff = MeanCI(c["mean_a_minus_b"], c["ci95_low"], c["ci95_high"], 10)
        lines.append(f"| {a} | {b} | {_interval(diff, 1)} | {c['verdict']} |")
    lines += [
        "",
        "Figures: `results/m3_baselines/baseline_results.png`, `results/m4_rl/rl_results.png`, "
        "`results/m4_rl/learning_curves.png`. Per-seed values: `runs.csv` in "
        "`results/m3_baselines/` and `results/m4_rl/`.",
        "",
    ]
    return lines


def _stress_results(d: ReportData) -> list[str]:
    scenarios = ["peak", "incident", "event", "emergency", "light", "emergency-light"]
    lines = [
        "### 6.2 Stress tests",
        "",
        "| Controller | " + " | ".join(scenarios) + " |",
        "|" + "---|" * (len(scenarios) + 1),
    ]
    for c in CONTROLLERS:
        lines.append(f"| {c} | " + " | ".join(_ci(d.ci(s, c)) for s in scenarios) + " |")
    lines += ["", "Average delay per vehicle (s), mean ± 95% CI over the 10 test seeds.", ""]

    for s in ("incident", "event", "emergency"):
        require(d.best(s) == "fixed-time", f"fixed-time is best in the {s} scenario")
    closure = [c for c in CONTROLLERS if d.paired("incident", c, "peak", c).high < 0]
    event_others = [
        paired_difference_ci(
            [float(r["other_mean_delay_s"]) for r in sorted(
                (r for r in d.event if r["controller"] == c), key=lambda r: int(r["seed"]))],
            d.values[("peak", c, "mean_delay_s")],
        )
        for c in CONTROLLERS
    ]  # fmt: skip
    require(max(BASELINES, key=lambda c: d.ci("peak", c).mean) == "max-pressure",
            "max-pressure is the worst baseline at the peak")  # fmt: skip
    light_best = d.ci("light", "max-pressure")
    light_others = {c: d.paired("light", c, "light", "max-pressure") for c in CONTROLLERS
                    if c != "max-pressure"}  # fmt: skip
    require(
        all(v.low > 0 for v in light_others.values()),
        "max-pressure is clearly better than every other controller in light traffic",
    )
    lines += [
        "**Overload scenarios.** In the incident, event and emergency scenarios fixed-time "
        "stays best, as at the peak. The road closure *lowers* the mean delay for "
        f"{len(closure)} of {len(CONTROLLERS)} controllers (paired against the peak): "
        "routes are fixed in this model, so the closure is the only thing that makes some "
        "drivers choose again, away from the jammed corridor (likely reason, not tested). "
        "The event's own vehicles start inside the network and skip the wait at its edge, "
        "which pulls the average down; "
        + (f"everyone else's delay shows no clear change against the peak for any of the "
           f"{len(CONTROLLERS)} controllers"
           if not any(ci.excludes_zero for ci in event_others)
           else f"everyone else's delay changes clearly against the peak for "
                f"{sum(ci.excludes_zero for ci in event_others)} of {len(CONTROLLERS)} "
                "controllers")
        + " (`results/m5_stress/event_vehicles.csv`).",
        "",
        "**Light traffic.** Max-pressure, the worst baseline in overload, is the best "
        f"controller ({_ci(light_best)} s), clearly ahead of every other controller "
        "(paired differences "
        + ", ".join(f"{c} +{_s(v.mean)} s" for c, v in light_others.items())
        + "). The RL runs were trained only on 75-100% of the peak's vehicles, so light "
        "traffic is outside their training.",
        "",
    ]  # fmt: skip

    lines += [
        "**Emergency vehicles** (delay per emergency vehicle in seconds: waiting to enter plus "
        f"time lost; priority detects a vehicle {PREEMPT_DISTANCE_M:.0f} m ahead and may hold "
        f"a green up to {MAX_PREEMPT_S:.0f} s, never shortening a yellow or all-red):",
        "",
        "| Controller | Peak, no priority | Peak, priority | Light, no priority | "
        "Light, priority |",
        "|---|---|---|---|---|",
    ]
    peak_changes, light_changes = [], []
    for c in CONTROLLERS:
        cells = []
        for scenario, store in (("emergency", peak_changes), ("emergency-light", light_changes)):
            plain = d.ev_delays(scenario, c)
            prio = d.ev_delays(scenario, c + PRIORITY)
            store.append(paired_difference_ci(prio, plain))
            cells += [_ci(mean_ci(plain)), _ci(mean_ci(prio))]
        lines.append(f"| {c} | " + " | ".join(cells) + " |")
    require(not any(ci.excludes_zero for ci in peak_changes),
            "priority changes no controller's emergency delay clearly at the peak")  # fmt: skip
    require(
        all(ci.high < 0 for ci in light_changes),
        "priority clearly lowers every controller's emergency delay in light traffic",
    )
    peak_rows = [r for r in d.emergency if r["scenario"] == "emergency"]
    wait = {c: mean_ci([float(r["mean_wait_s"]) for r in peak_rows if r["controller"] == c]).mean
            for c in CONTROLLERS}  # fmt: skip
    finished = {c: sum(int(r["finished"]) for r in peak_rows if r["controller"] == c)
                for c in CONTROLLERS}  # fmt: skip
    trips = sum(int(r["vehicles"]) for r in peak_rows if r["controller"] == "fixed-time")
    lines += [
        "",
        "At the peak, priority makes no clear difference for any controller: signals cannot "
        "clear a gridlocked queue in front of the vehicle. Without priority the emergency "
        f"vehicles wait {_s(min(wait.values()))}-{_s(max(wait.values()))} s on average just "
        f"to enter the network, and few trips finish ({finished['fixed-time']} of {trips} "
        f"with fixed-time, {min(v for c, v in finished.items() if c != 'fixed-time')}-"
        f"{max(v for c, v in finished.items() if c != 'fixed-time')} with the others). "
        "In light traffic it lowers the emergency "
        f"delay clearly for every controller, by {_s(min(-c.mean for c in light_changes))}-"
        f"{_s(max(-c.mean for c in light_changes))} s. Figures: "
        "`results/m5_stress/stress_delay.png`, `results/m5_stress/emergency.png`.",
        "",
    ]
    return lines


def _vision_results(d: ReportData) -> list[str]:
    def group(step: float, jitter: float) -> tuple[int, int, int]:
        rows = [r for r in d.synthetic if float(r["step_s"]) == step
                and float(r["jitter_px"]) == jitter]  # fmt: skip
        total = sum(int(r["vehicles"]) for r in rows)
        wrong = sum(int(r["complete_but_wrong"]) for r in rows)
        return total, sum(int(r["complete"]) for r in rows) - wrong, wrong

    steps = sorted({float(r["step_s"]) for r in d.synthetic})
    jitters = sorted({float(r["jitter_px"]) for r in d.synthetic})
    exact = [s for s in steps if all(group(s, j)[1] == group(s, j)[0] for j in jitters)]
    require(bool(exact) and exact[0] == steps[0], "the counting is exact at the shortest step")
    first_wrong = next((s for s in steps if any(group(s, j)[2] for j in jitters)), None)
    total = group(steps[0], 0.0)[0]
    return [
        "### 6.3 Video counting",
        "",
        "The counting logic (counting lines, entry and exit, turn, 15-minute intervals) was "
        "checked on SUMO vehicle positions shown to a pretend camera (turned and in "
        f"perspective), where every vehicle's true movement is known: {total} vehicles over "
        "three seeds. With a position at least every "
        f"{max(exact):g} s, every vehicle is counted with the right movement, even with "
        f"{max(jitters):g} px of random position noise. With longer gaps, vehicles leave the "
        "picture between two positions and are reported as incomplete rather than guessed"
        + (f"; from {first_wrong:g} s with noise, a few are counted wrongly" if first_wrong
           else "")
        + ". Real video is processed at about 10 frames per second. Detection and tracking "
        "ran end to end on a public clip; **the counting accuracy on DeLand video is not "
        "measured**: it needs the owner's videos and a hand count "
        "(`results/m6_vision/synthetic_check.md`, `results/m6_vision/public_clip_demo.md`).",
        "",
    ]  # fmt: skip


def _discussion(d: ReportData) -> list[str]:
    green = {c: d.ci("peak", c, "main_green_share").mean for c in CONTROLLERS}
    require(all(green["fixed-time"] > g for c, g in green.items() if c != "fixed-time"),
            "fixed-time gives the main road the most green at the peak")  # fmt: skip
    changes = {c: d.ci("peak", c, "phase_changes_per_hour").mean for c in CONTROLLERS}
    busiest_baseline = max(changes[c] for c in BASELINES)
    frequent = [c for c in RL_RUNS if changes[c] >= 1.25 * busiest_baseline]
    rl_delays = [d.ci("peak", c).mean for c in RL_RUNS]
    words = {0: "None", 1: "One", 2: "Two", 3: "All three"}
    return [
        "## 7. Discussion",
        "",
        "**Why fixed-time wins in overload.** It gives the main road the most green "
        f"({_pct(green['fixed-time'])} of the hour at the corridor signals, against "
        + ", ".join(f"{_pct(green[c])} for {c}" for c in CONTROLLERS if c != "fixed-time")
        + "). Its plan is computed from the scenario's own hourly demand, its greens are not "
        f"capped at {MAX_GREEN_S:.0f} s, and it runs a green wave along Woodland. The "
        f"adaptive controllers only see {SENSING_RANGE_M:.0f} m of each approach. Likely "
        "reason, not tested: in this overload the zones on busy and quiet approaches are "
        "both full, so they look alike and the green is shared more evenly than the demand. "
        "The light scenario fits this explanation: when queues fit inside the zones, "
        "max-pressure measures them well and wins.",
        "",
        "**Why RL does not beat the best baseline.** The reward counts halted vehicles inside "
        "the sensing zones only, so it cannot see the queue beyond them or the vehicles still "
        "waiting to enter the network, both of which the delay metric counts. The three "
        "training runs "
        f"end far apart (test delay {_s(min(rl_delays))}-{_s(max(rl_delays))} s), so one "
        f"training run would prove little. {words[len(frequent)]} of them change phase at "
        "least 25% more often than the busiest baseline ("
        + ", ".join(f"{c} {_s(changes[c])}" for c in CONTROLLERS)
        + " changes per signal-hour); every change costs a yellow and an all-red. The RL "
        "setup was deliberately untuned (one hyperparameter setting, a fixed budget), like "
        "the baselines' zero tuning; a larger budget, a reward that sees further, or longer "
        "sensing for all adaptive controllers were not tried.",
        "",
        "**What this does and does not say.** It does not say that RL cannot control traffic "
        "well, nor anything about the signals running in DeLand today (the corridor may "
        "already use adaptive control). It says that under one fair protocol, on this "
        "over-capacity model, an untuned RL controller did not beat a well-designed "
        "fixed-time plan, and that the ranking of controllers depends on the traffic level.",
        "",
    ]  # fmt: skip


def _limitations() -> list[str]:
    return [
        "## 8. Threats to validity and limitations",
        "",
        "1. **Uncalibrated, over-capacity demand.** The main threat. Delays are lower bounds "
        "(vehicles stuck outside the network count only their waiting time until the run "
        "ends), and the ranking in normal peak traffic may differ, as the light scenario "
        "shows. Turning-movement counts and a field walk are needed (section 10).",
        "2. **Network details from OpenStreetMap.** Lanes, turn pockets, the turn ban at "
        "Woodland & New York and junction control are unverified in the field.",
        "3. **Static routes.** Drivers never reroute around jams except when a road is "
        "closed; this likely explains why the closure lowered delay.",
        "4. **Hypothetical scenarios.** The event size is a placeholder; the light level is "
        "a scaling of the peak, not a measured off-peak hour; emergency vehicles obey the "
        "signals and nobody pulls over for them.",
        "5. **One RL setting.** Three training runs of one untuned configuration; other "
        "rewards, budgets or sensing ranges could change the RL result.",
        "6. **Simulation only.** SUMO 1.28 with default driver behaviour and a European "
        "emission model (CO2 used only to compare controllers).",
        "7. **Video counts not yet measured**, so the counting accuracy is unknown.",
        "",
    ]


def _reproducibility() -> list[str]:
    inputs = ["network/deland.net.xml", "network/demand/peak.rou.xml",
              "network/tls/fixed_time.add.xml", "network/tls/actuated.add.xml"]  # fmt: skip
    return [
        "## 9. Reproducibility",
        "",
        "Every number in this report is read from committed result tables by "
        "`scripts/m7_build_report.py`; every table is written by a milestone script from "
        "frozen inputs (OSM snapshot, FDOT downloads with SHA-256, route and signal files, "
        "RL checkpoints). Continuous integration rebuilds the network, the demand, the "
        "scenario files, the synthetic vision check and the dashboard export on Windows, "
        "macOS and Linux and fails if any committed file changes; it also reruns one seed of "
        "every baseline and of an RL policy and checks that they see the same vehicles. Full "
        "reruns:",
        "",
        "```bash",
        "uv sync --extra rl --extra vision",
        "uv run --extra rl --extra vision python scripts/run_baselines.py",
        "uv run --extra rl --extra vision python scripts/m4_train_rl.py --run 0",
        "uv run --extra rl --extra vision python scripts/m4_evaluate_rl.py",
        "uv run --extra rl --extra vision python scripts/m5_stress_tests.py",
        "uv run --extra rl --extra vision python scripts/m6_synthetic_check.py",
        "uv run --extra rl --extra vision python scripts/m7_export_dashboard.py",
        "uv run --extra rl --extra vision python scripts/m7_build_report.py",
        "```",
        "",
        f"Simulator: SUMO {sumo_version()}. Main inputs (SHA-256, first 16 characters): "
        + "; ".join(f"`{p}` `{fingerprint(REPO_ROOT / p)}`" for p in inputs)
        + ". Dashboard export: `results/m7_export/omniflow_dashboard.json` (provisional "
        "format, JSON Schema in `src/omniflow/export/dashboard.schema.json`).",
        "",
    ]  # fmt: skip


def _data_needed(d: ReportData) -> list[str]:
    st = d.status
    return [
        "## 10. Data still needed",
        "",
        "1. Video of the 16:30-17:30 peak at signals #14, #12, #18 and #2, with a "
        f"15-minute hand count of each ({st['turning_movement_rows_measured']} of "
        f"{st['turning_movement_rows']} turning-movement rows measured so far; guide in "
        "`data/videos/README.md`).",
        "2. A field walk of the corridor (`results/m1_network/field_checklist.md`).",
        "3. Signal timing sheets and the control system in use (Volusia County Traffic "
        "Engineering).",
        "4. The size of a large Stetson event (cars, parking areas, times).",
        "5. A sample of the JSON the OmniFlow dashboard loads, to fix the export format.",
        "",
    ]


def _references() -> list[str]:
    return [
        "## References",
        "",
        "* P. A. Lopez et al. Microscopic Traffic Simulation using SUMO. IEEE ITSC, 2018.",
        "* F. V. Webster. Traffic Signal Settings. Road Research Technical Paper No. 39, 1958.",
        "* P. Varaiya. Max pressure control of a network of signalized intersections. "
        "Transportation Research Part C 36, 2013.",
        "* J. Schulman et al. Proximal Policy Optimization Algorithms. arXiv:1707.06347, 2017.",
        "* A. Raffin et al. Stable-Baselines3: Reliable Reinforcement Learning "
        "Implementations. JMLR 22(268), 2021.",
        "* J. K. Gupta, M. Egorov, M. Kochenderfer. Cooperative Multi-Agent Control Using "
        "Deep Reinforcement Learning. AAMAS Workshops, 2017.",
        "* J. Ault, G. Sharon. Reinforcement Learning Benchmarks for Traffic Signal Control. "
        "NeurIPS Datasets and Benchmarks, 2021.",
        "* P. Henderson et al. Deep Reinforcement Learning that Matters. AAAI, 2018.",
        "* Y. Zhang et al. ByteTrack: Multi-Object Tracking by Associating Every Detection "
        "Box. ECCV, 2022.",
        "* FHWA. Traffic Analysis Toolbox Volume III: Guidelines for Applying Traffic "
        "Microsimulation Modeling Software. 2004, updated 2019.",
        "* Florida Department of Transportation, Florida Traffic Online (AADT and K factors).",
        "* OpenStreetMap contributors (ODbL).",
        "",
    ]


def build_report() -> str:
    """The whole REPORT.md text."""
    d = ReportData()
    sections = [
        "# Fair comparison of reinforcement-learning and conventional signal control on a "
        "digital twin of downtown DeLand, Florida",
        "",
        "*OmniFlow Real technical report. Generated by `scripts/m7_build_report.py` from the "
        "committed result tables: do not edit by hand, rerun the script.*",
        "",
        *_status_box(d),
        *_abstract(d),
        *_introduction(),
        *_network(d),
        *_demand(d),
        *_controllers(d),
        *_protocol(d),
        *_peak_results(d),
        *_stress_results(d),
        *_vision_results(d),
        *_discussion(d),
        *_limitations(),
        *_reproducibility(),
        *_data_needed(d),
        *_references(),
    ]
    return "\n".join(sections).rstrip("\n") + "\n"
