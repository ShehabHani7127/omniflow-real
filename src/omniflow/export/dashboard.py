"""Build the JSON file for the OmniFlow web dashboard (M7).

**The format is provisional.** The dashboard's real input format is not known
yet (DESIGN.md 10.2): no sample of the JSON it loads has been provided. Until
then this module writes one self-describing file, versioned by
``schema_version`` and documented by ``dashboard.schema.json`` (JSON Schema),
that a small adapter in the dashboard can read. When a sample arrives, the
export is changed to match it and the version goes up.

Everything comes from committed files, never from a simulation run here:

* intersections from ``results/m1_network/signals.csv`` (with coordinates);
* every run from the ``runs.csv`` tables of M3, M4 and M5;
* paired comparisons from the ``comparisons.csv`` tables of M3 and M4;
* emergency-vehicle delays from ``results/m5_stress/emergency_vehicles.csv``;
* the state of the input data (placeholders, calibration, video counts).

The file is rebuilt byte for byte from those inputs (no timestamps, numbers
rounded to fixed decimals), so CI checks it like every other result table.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from omniflow.config import (
    ANALYSIS_BEGIN_S,
    ANALYSIS_END_S,
    MODELLED_HOUR,
    SIM_END_S,
    TEST_SEEDS,
)
from omniflow.metrics.report import fingerprint
from omniflow.metrics.stats import mean_ci
from omniflow.paths import REPO_ROOT, RESULTS_DIR
from omniflow.stress.report import PRIORITY, SCENARIO_INFOS
from omniflow.sumo_tools import sumo_version

SCHEMA_VERSION = "0.1.0"
FORMAT_STATUS = (
    "provisional: the dashboard's own input format is not known yet; this file "
    "describes itself and is documented by src/omniflow/export/dashboard.schema.json"
)
SCHEMA_FILE = Path(__file__).with_name("dashboard.schema.json")
REPOSITORY = "https://github.com/ShehabHani7127/omniflow-real"

M1_SIGNALS = RESULTS_DIR / "m1_network" / "signals.csv"
M2_CALIBRATION = RESULTS_DIR / "m2_demand" / "calibration.csv"
RUN_TABLES = (
    RESULTS_DIR / "m3_baselines" / "runs.csv",
    RESULTS_DIR / "m4_rl" / "runs.csv",
    RESULTS_DIR / "m5_stress" / "runs.csv",
)
COMPARISON_TABLES = (
    RESULTS_DIR / "m3_baselines" / "comparisons.csv",
    RESULTS_DIR / "m4_rl" / "comparisons.csv",
)
EMERGENCY_CSV = RESULTS_DIR / "m5_stress" / "emergency_vehicles.csv"
EVENT_CSV = REPO_ROOT / "data" / "events" / "stetson_event.csv"
TURNING_COUNTS_CSV = REPO_ROOT / "data" / "counts" / "turning_movements.csv"

#: (id, label, unit, lower is better, decimals, definition) of every exported metric.
METRICS = (
    ("mean_delay_s", "Average delay per vehicle", "s", True, 2,
     "Time lost against free-flow driving plus time waiting to enter the network, per vehicle "
     "scheduled to depart in the analysis hour (vehicles that never entered included)."),
    ("mean_queue_veh", "Average queue per signal lane", "vehicles", True, 4,
     "Halted vehicles per incoming signal lane, averaged over the analysis hour."),
    ("throughput_veh_h", "Throughput", "vehicles / hour", False, 1,
     "Vehicles of the analysis-hour cohort that finished their trip, per hour."),
    ("co2_g_per_veh", "CO2 per vehicle", "g", True, 2,
     "SUMO's default (European) emission model; for comparing controllers only."),
    ("incomplete_share", "Not finished or never entered", "share (0-1)", True, 4,
     "Share of the cohort that did not finish by the end of the run, or never entered."),
    ("teleports", "Teleports", "per run", True, 1,
     "Vehicles SUMO removed after 300 s stuck and put back further on: a sign of gridlock."),
    ("phase_changes_per_hour", "Phase changes", "per signal and hour", True, 2,
     "How often a signal changed phase; every change costs a yellow and an all-red."),
    ("main_green_share", "Main-road green share", "share (0-1)", False, 4,
     "Share of the hour the Woodland Blvd through phase was green at the corridor signals."),
)  # fmt: skip

#: Controller families and descriptions (a "+priority" suffix adds the emergency layer).
CONTROLLERS = {
    "fixed-time": ("fixed-time", "Webster cycle and splits from the demand, green wave on "
                   "Woodland Blvd southbound"),
    "actuated": ("actuated", "SUMO actuated control, each green 7-60 s, extended while "
                 "vehicles arrive"),
    "max-pressure": ("max-pressure", "Every 5 s after minimum green, the phase with the "
                     "highest pressure in 100 m zones"),
    "rl-run0": ("reinforcement learning", "PPO, shared policy, training run 0 (checkpoint "
                "chosen on validation seeds)"),
    "rl-run1": ("reinforcement learning", "PPO, shared policy, training run 1"),
    "rl-run2": ("reinforcement learning", "PPO, shared policy, training run 2"),
}  # fmt: skip


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _intersections() -> list[dict]:
    return [
        {
            "signal_no": int(row["signal_no"]),
            "name": row["name"],
            "sumo_tls_id": row["tls_id"],
            "lat": float(row["lat"]),
            "lon": float(row["lon"]),
            "approaches": int(row["approaches"]),
            "phases": int(row["phases"]),
        }
        for row in _read_csv(M1_SIGNALS)
    ]


def _scenarios(event_placeholder: bool) -> list[dict]:
    over_capacity = {"peak", "incident", "event", "emergency"}
    return [
        {
            "id": info.name,
            "title": info.title,
            "description": info.description,
            "compared_against": None if info.name == "peak" else info.reference,
            "built_on_over_capacity_peak": info.name in over_capacity,
            "contains_placeholder_data": info.name == "event" and event_placeholder,
        }
        for info in SCENARIO_INFOS
    ]


def _controllers(names: set[str]) -> list[dict]:
    """Describe every controller that has runs, in the order of ``CONTROLLERS``."""
    unknown = {n.removesuffix(PRIORITY) for n in names} - set(CONTROLLERS)
    if unknown:
        raise ValueError(f"controllers without a description: {sorted(unknown)}")
    order = list(CONTROLLERS)
    result = []
    for name in sorted(names, key=lambda n: (order.index(n.removesuffix(PRIORITY)), n)):
        base = name.removesuffix(PRIORITY)
        family, description = CONTROLLERS[base]
        priority = name.endswith(PRIORITY)
        if priority:
            description += "; plus the shared emergency-vehicle priority layer"
        result.append({"id": name, "base": base, "family": family, "description": description,
                       "emergency_priority": priority})  # fmt: skip
    return result


def _runs() -> dict[tuple[str, str], dict[int, dict[str, str]]]:
    """(scenario, controller) -> seed -> run row, from every run table."""
    runs: dict[tuple[str, str], dict[int, dict[str, str]]] = defaultdict(dict)
    for table in RUN_TABLES:
        for row in _read_csv(table):
            key, seed = (row["scenario"], row["controller"]), int(row["seed"])
            if seed in runs[key]:
                raise ValueError(f"run {key} seed {seed} appears twice ({table.name})")
            runs[key][seed] = row
    return runs


def _results(runs: dict[tuple[str, str], dict[int, dict[str, str]]]) -> list[dict]:
    order = [info.name for info in SCENARIO_INFOS]
    results = []
    for (scenario, controller), by_seed in sorted(
        runs.items(), key=lambda item: (order.index(item[0][0]), item[0][1])
    ):
        seeds = sorted(by_seed)
        for metric, _, _, _, decimals, _ in METRICS:
            values = [float(by_seed[s][metric]) for s in seeds]
            ci = mean_ci(values)
            results.append({
                "scenario": scenario,
                "controller": controller,
                "metric": metric,
                "mean": round(float(ci.mean), decimals),
                "ci95_low": round(float(ci.low), decimals),
                "ci95_high": round(float(ci.high), decimals),
                "n_seeds": len(seeds),
                "seeds": seeds,
                "per_seed": [round(float(v), decimals) for v in values],
            })  # fmt: skip
    return results


def _emergency() -> list[dict]:
    """Emergency-vehicle delay per scenario and controller (mean over seeds of each run's mean)."""
    groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in _read_csv(EMERGENCY_CSV):
        groups[(row["scenario"], row["controller"])].append(row)
    result = []
    for (scenario, controller), rows in sorted(groups.items()):
        rows.sort(key=lambda r: int(r["seed"]))
        delays = [float(r["mean_delay_s"]) for r in rows]
        ci = mean_ci(delays)
        result.append({
            "scenario": scenario,
            "controller": controller,
            "mean_delay_s": round(float(ci.mean), 2),
            "ci95_low": round(float(ci.low), 2),
            "ci95_high": round(float(ci.high), 2),
            "n_seeds": len(rows),
            "seeds": [int(r["seed"]) for r in rows],
            "per_seed_mean_delay_s": [round(float(d), 2) for d in delays],
            "vehicles": sum(int(r["vehicles"]) for r in rows),
            "entered": sum(int(r["entered"]) for r in rows),
            "finished": sum(int(r["finished"]) for r in rows),
        })  # fmt: skip
    return result


def _comparisons() -> list[dict]:
    rows = []
    for table in COMPARISON_TABLES:
        for row in _read_csv(table):
            rows.append({
                "scenario": "peak",
                "a": row["a"],
                "b": row["b"],
                "metric": row["metric"],
                "mean_a_minus_b": float(row["mean_a_minus_b"]),
                "ci95_low": float(row["ci95_low"]),
                "ci95_high": float(row["ci95_high"]),
                "verdict": row["verdict"],
                "source": _rel(table),
            })  # fmt: skip
    return rows


def _data_status() -> tuple[dict, list[str]]:
    calibration = _read_csv(M2_CALIBRATION)
    fit = [r for r in calibration if r["holdout"] == "no"]
    held = [r for r in calibration if r["holdout"] == "yes"]
    event = _read_csv(EVENT_CSV)
    event_placeholder = any(r["is_placeholder"].strip().lower() == "true" for r in event)
    counts = _read_csv(TURNING_COUNTS_CSV)
    measured = [r for r in counts if r["is_placeholder"].strip().lower() == "false"]
    status = {
        "calibration_locations_geh_below_5": sum(float(r["geh"]) < 5 for r in fit),
        "calibration_locations": len(fit),
        "holdout_locations_geh_below_5": sum(float(r["geh"]) < 5 for r in held),
        "holdout_locations": len(held),
        "demand_calibrated": False,
        "peak_over_capacity": True,
        "event_size_is_placeholder": event_placeholder,
        "turning_movement_rows_measured": len(measured),
        "turning_movement_rows": len(counts),
        "vision_accuracy_measured": False,
    }
    warnings = [
        "The peak demand (FDOT design hour) is over capacity in the simulated network and the "
        f"demand is not calibrated (GEH < 5 at {status['calibration_locations_geh_below_5']} "
        f"of {status['calibration_locations']} calibration locations and "
        f"{status['holdout_locations_geh_below_5']} of {status['holdout_locations']} hold-out "
        "locations). Peak results describe heavy overload, not normal peak traffic; delays "
        "are lower bounds.",
        "The light scenario is hypothetical (every flow x 0.2), not calibrated.",
        "Results are for simulated controllers, not for the signals running in DeLand today "
        "(the corridor may already have adaptive control).",
    ]
    if event_placeholder:
        warnings.append("The event scenario's size is a PLACEHOLDER, not data.")
    if not measured:
        warnings.append("No turning-movement count has been measured yet (video counts pending).")
    return status, warnings


def build_export() -> dict:
    """The whole export as a dictionary (written by ``write_export``)."""
    status, warnings = _data_status()
    runs = _runs()
    inputs = [M1_SIGNALS, M2_CALIBRATION, *RUN_TABLES, *COMPARISON_TABLES, EMERGENCY_CSV,
              EVENT_CSV, TURNING_COUNTS_CSV]  # fmt: skip
    return {
        "schema_version": SCHEMA_VERSION,
        "format_status": FORMAT_STATUS,
        "project": {
            "name": "OmniFlow Real",
            "study_area": "Downtown DeLand, Florida: Woodland Blvd (US 17-92) from Stetson "
            "University through downtown, plus the New York Ave (SR 44) crossing",
            "repository": REPOSITORY,
        },
        "provenance": {
            "generated_by": "scripts/m7_export_dashboard.py",
            "simulator": f"SUMO {sumo_version()}",
            "inputs": [{"file": _rel(p), "sha256_16": fingerprint(p)} for p in inputs],
        },
        "experiment": {
            "modelled_hour": f"{MODELLED_HOUR[0]}-{MODELLED_HOUR[1]} on a school-day weekday",
            "analysis_window_s": [ANALYSIS_BEGIN_S, ANALYSIS_END_S],
            "simulation_end_s": SIM_END_S,
            "test_seeds": list(TEST_SEEDS),
            "confidence_intervals": "95%, Student t over seeds",
        },
        "data_status": status,
        "warnings": warnings,
        "metrics": [
            {
                "id": m,
                "label": label,
                "unit": unit,
                "lower_is_better": lower,
                "definition": definition,
            }
            for m, label, unit, lower, _, definition in METRICS
        ],
        "intersections": _intersections(),
        "scenarios": _scenarios(status["event_size_is_placeholder"]),
        "controllers": _controllers({controller for _, controller in runs}),
        "results": _results(runs),
        "comparisons": _comparisons(),
        "emergency_vehicles": _emergency(),
    }


def write_export(data: dict, json_file: Path) -> None:
    """Write the export with fixed formatting (two-space indent, LF, final newline)."""
    json_file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    json_file.write_text(text, encoding="utf-8", newline="\n")


def load_schema() -> dict:
    """The JSON Schema that documents and checks the export."""
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
