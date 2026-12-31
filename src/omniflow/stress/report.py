"""Tables, figures and the summary of the stress tests (M5).

Every scenario is analysed with the same metric code as M3 and M4
(``omniflow.metrics``). Two additions:

* the change of each controller's delay against its own result in a
  reference scenario (the peak, or the light demand), paired by seed: how much
  worse, or better, the disturbance makes that controller;
* the emergency vehicles' own trips, with and without the priority layer,
  split into time spent waiting to enter the network and time lost after
  entering (only the second can be helped by the signals directly);
* in the event scenario, the delay of the event's own vehicles and of
  everyone else, kept apart: a mean over all vehicles mixes the two groups.
"""

from __future__ import annotations

import csv
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from omniflow.config import ANALYSIS_BEGIN_S, ANALYSIS_END_S, SIM_END_S
from omniflow.metrics.core import RunMetrics, scheduled_departure
from omniflow.metrics.report import (
    AXIS,
    INK_PRIMARY,
    INK_SECONDARY,
    SURFACE,
    controller_colour,
    summary_table,
    values,
)
from omniflow.metrics.stats import MeanCI, mean_ci, paired_difference_ci
from omniflow.stress.scenarios import LIGHT_DEMAND_SCALE

#: Neutral grey for legend swatches that stand for "any controller".
NEUTRAL = "#8a8984"
PRIORITY = "+priority"


@dataclass(frozen=True)
class ScenarioInfo:
    """How a scenario is named, described and compared in the reports.

    Attributes:
        name: Scenario name, as in ``runs.csv``.
        title: Panel title in the figures.
        description: One line for the scenario table.
        reference: The scenario its changes are measured against.
        row: Figure row: 0 for scenarios built on the over-capacity peak,
            1 for those built on the light demand.
    """

    name: str
    title: str
    description: str
    reference: str = "peak"
    row: int = 0


#: Every M5 scenario: name, figure title, one-line description, reference.
SCENARIO_INFOS = (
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
)  # fmt: skip


@dataclass(frozen=True)
class EmergencyTrip:
    """One emergency vehicle's trip, from SUMO's tripinfo output.

    Attributes:
        vehicle: Vehicle id.
        entered: Whether it got into the network before the end.
        finished: Whether it reached the end of its route before the end.
        wait_s: Time waiting to enter (departDelay), up to the end if it never entered.
        loss_s: Time lost after entering against free driving (timeLoss).
    """

    vehicle: str
    entered: bool
    finished: bool
    wait_s: float
    loss_s: float

    @property
    def delay_s(self) -> float:
        """Total delay, defined like every other vehicle's (DESIGN.md 8.2)."""
        return self.wait_s + self.loss_s


def emergency_trips(tripinfo: Path, vehicle_type: str = "emergency") -> list[EmergencyTrip]:
    """Every emergency vehicle's trip in one run (unfinished and never-entered ones included)."""
    trips = []
    for record in ET.parse(tripinfo).getroot():
        if record.get("vType") == vehicle_type:
            trips.append(
                EmergencyTrip(
                    vehicle=record.get("id", ""),
                    entered=float(record.get("depart", -1)) >= 0,
                    finished=float(record.get("arrival", -1)) >= 0,
                    wait_s=float(record.get("departDelay", 0)),
                    loss_s=float(record.get("timeLoss", 0)),
                )
            )
    return trips


def emergency_delays(tripinfo: Path, vehicle_type: str = "emergency") -> list[float]:
    """Total delay of every emergency vehicle in one run."""
    return [trip.delay_s for trip in emergency_trips(tripinfo, vehicle_type)]


EMERGENCY_FIELDS = ["scenario", "controller", "seed", "vehicles", "entered", "finished",
                    "mean_delay_s", "mean_wait_s", "mean_loss_s"]  # fmt: skip


def emergency_row(scenario: str, controller: str, seed: int, trips: list[EmergencyTrip]) -> dict:
    """One CSV row: the emergency vehicles of one run, averaged over the vehicles."""
    n = len(trips)
    return {
        "scenario": scenario,
        "controller": controller,
        "seed": seed,
        "vehicles": n,
        "entered": sum(t.entered for t in trips),
        "finished": sum(t.finished for t in trips),
        "mean_delay_s": round(sum(t.delay_s for t in trips) / n, 3),
        "mean_wait_s": round(sum(t.wait_s for t in trips) / n, 3),
        "mean_loss_s": round(sum(t.loss_s for t in trips) / n, 3),
    }


def write_emergency_csv(rows: list[dict], csv_file: Path) -> None:
    """Write the emergency rows, sorted by scenario, controller and seed."""
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, EMERGENCY_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: (r["scenario"], r["controller"], r["seed"])))


def read_emergency_csv(csv_file: Path) -> list[dict]:
    """Read the emergency rows back, with numbers as numbers."""
    with csv_file.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for key in ("seed", "vehicles", "entered", "finished"):
            row[key] = int(row[key])
        for key in ("mean_delay_s", "mean_wait_s", "mean_loss_s"):
            row[key] = float(row[key])
    return rows


def emergency_values(rows: list[dict], scenario: str, controller: str, field: str) -> list[float]:
    """One emergency field for every seed of one scenario and controller, ordered by seed."""
    chosen = sorted((r for r in rows if (r["scenario"], r["controller"]) == (scenario, controller)),
                    key=lambda r: r["seed"])  # fmt: skip
    return [float(r[field]) for r in chosen]


#: Vehicles of the event scenario have IDs starting with this
#: (``scenarios.write_event_routes`` names its flows event0, event1, ...).
EVENT_ID_PREFIX = "event"
EVENT_FIELDS = ["controller", "seed", "event_vehicles", "event_mean_delay_s", "other_vehicles",
                "other_mean_delay_s"]  # fmt: skip


def event_split_row(
    tripinfo: Path,
    controller: str,
    seed: int,
    *,
    sim_end_s: float = SIM_END_S,
    begin_s: float = ANALYSIS_BEGIN_S,
    end_s: float = ANALYSIS_END_S,
) -> dict:
    """Mean delay of the event's vehicles and of all other vehicles, in one run's cohort.

    The cohort and the delay are defined exactly as in ``omniflow.metrics.core``:
    vehicles scheduled to depart in the analysis hour; delay = time lost after
    entering + time waiting to enter (vehicles that never entered included).
    """
    groups: dict[bool, list[float]] = {True: [], False: []}
    for _, trip in ET.iterparse(tripinfo, events=("end",)):
        if trip.tag != "tripinfo" or not begin_s <= scheduled_departure(trip, sim_end_s) < end_s:
            continue
        delay = float(trip.get("timeLoss", "0")) + float(trip.get("departDelay", "0"))
        groups[trip.get("id", "").startswith(EVENT_ID_PREFIX)].append(delay)
    event, other = groups[True], groups[False]
    return {
        "controller": controller,
        "seed": seed,
        "event_vehicles": len(event),
        "event_mean_delay_s": round(sum(event) / len(event), 3) if event else 0.0,
        "other_vehicles": len(other),
        "other_mean_delay_s": round(sum(other) / len(other), 3) if other else 0.0,
    }


def write_event_csv(rows: list[dict], csv_file: Path) -> None:
    """Write the event split, one row per controller and seed."""
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=EVENT_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_event_csv(csv_file: Path) -> list[dict]:
    """Read ``write_event_csv``'s file back, with numbers as numbers."""
    with csv_file.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["seed"] = int(row["seed"])
        for key in ("event_vehicles", "other_vehicles"):
            row[key] = int(row[key])
        for key in ("event_mean_delay_s", "other_mean_delay_s"):
            row[key] = float(row[key])
    return rows


def _event_section(event: list[dict], runs: list[RunMetrics], controllers: list[str]) -> list[str]:
    """The event split table: event vehicles, everyone else, and everyone else vs the peak."""
    peak = [r for r in runs if r.scenario == "peak"]
    lines = [
        "## Event: the event's vehicles and everyone else",
        "",
        "The event's vehicles start inside the network, on campus streets, so they skip most "
        "of the wait to enter at the edge of the map that dominates the peak's delay. A mean "
        "over all vehicles therefore mixes two different groups. Here they are kept apart; the "
        "last columns compare everyone else with the same controller's peak, paired by seed.",
        "",
        "| Controller | Event vehicles per run | Their delay (s) | Everyone else's delay (s) "
        "| Everyone else minus peak (s) | Verdict |",
        "|---|---|---|---|---|---|",
    ]
    for c in controllers:
        rows = sorted((r for r in event if r["controller"] == c), key=lambda r: r["seed"])
        if not rows:
            continue
        others = [r["other_mean_delay_s"] for r in rows]
        change = paired_difference_ci(others, values(peak, c, "mean_delay_s"))
        own = mean_ci([r["event_mean_delay_s"] for r in rows])
        rest = mean_ci(others)
        count = sum(r["event_vehicles"] for r in rows) / len(rows)
        lines.append(
            f"| {c} | {count:,.0f} | {own.mean:,.0f} ± {own.half_width:,.0f} | "
            f"{rest.mean:,.0f} ± {rest.half_width:,.0f} | {_interval(change)} | "
            f"{_verdict(change, 'event', 'peak')} |"
        )
    return [*lines, ""]


def scenario_tables(
    runs: list[RunMetrics], scenarios: list[str], controllers: dict[str, list[str]]
) -> dict[str, dict[tuple[str, str], MeanCI]]:
    """Per scenario, the M3-style summary table of its controllers."""
    return {
        s: summary_table([r for r in runs if r.scenario == s], controllers[s]) for s in scenarios
    }


def write_scenario_summary_csv(
    tables: dict[str, dict[tuple[str, str], MeanCI]], csv_file: Path
) -> None:
    """One row per scenario, controller and metric."""
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["scenario", "controller", "metric", "mean", "ci95_low", "ci95_high",
                         "seeds"])  # fmt: skip
        for scenario, table in tables.items():
            for (controller, metric), ci in table.items():
                writer.writerow([scenario, controller, metric, round(ci.mean, 6),
                                 round(ci.low, 6), round(ci.high, 6), ci.n])  # fmt: skip


def change_against(
    runs: list[RunMetrics], scenario: str, reference: str, controller: str
) -> MeanCI:
    """Paired change of mean delay: ``scenario`` minus ``reference``, same controller and seeds."""
    here = values([r for r in runs if r.scenario == scenario], controller, "mean_delay_s")
    base = controller.removesuffix(PRIORITY)
    there = values([r for r in runs if r.scenario == reference], base, "mean_delay_s")
    return paired_difference_ci(here, there)


def _style(ax: plt.Axes) -> None:
    ax.set_facecolor(SURFACE)
    ax.tick_params(axis="y", colors=INK_SECONDARY, labelsize=8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)


def _bars(ax: plt.Axes, cis: list[MeanCI], colours: list[str], top: float) -> None:
    """Bars with 95% intervals and value labels, the same way in every panel."""
    positions = range(len(cis))
    ax.bar(positions, [ci.mean for ci in cis], width=0.62, color=colours, zorder=2)
    errors = [[ci.mean - ci.low for ci in cis], [ci.high - ci.mean for ci in cis]]
    ax.errorbar(positions, [ci.mean for ci in cis], yerr=errors, fmt="none",
                ecolor=INK_PRIMARY, elinewidth=1.2, capsize=3, zorder=3)  # fmt: skip
    for x, ci in zip(positions, cis, strict=True):
        ax.text(x, ci.high + top * 0.015, f"{ci.mean:,.0f}", ha="center", va="bottom",
                fontsize=7.5, color=INK_PRIMARY, rotation=90)  # fmt: skip
    ax.set_ylim(0, top * 1.25)


def plot_scenario_delays(
    tables: dict[str, dict[tuple[str, str], MeanCI]],
    infos: list[ScenarioInfo],
    controllers: list[str],
    png: Path,
) -> None:
    """Mean delay per controller and scenario: one panel per scenario, one row per base demand.

    Panels in a row share their y axis (same base demand, comparable sizes);
    the two rows have their own axes, because light traffic is far smaller.
    """
    rows = [[i for i in infos if i.row == k] for k in sorted({i.row for i in infos})]
    columns = max(len(row) for row in rows)
    with plt.style.context("default"), matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        fig, axes = plt.subplots(len(rows), columns, figsize=(3.3 * columns + 0.8, 4.3 * len(rows)),
                                 facecolor=SURFACE, squeeze=False)  # fmt: skip
        for r, row in enumerate(rows):
            top = max(tables[i.name][(c, "mean_delay_s")].high for i in row for c in controllers)
            for k in range(columns):
                ax = axes[r][k]
                if k >= len(row):
                    ax.set_visible(False)
                    continue
                info = row[k]
                cis = [tables[info.name][(c, "mean_delay_s")] for c in controllers]
                _style(ax)
                _bars(ax, cis, [controller_colour(c) for c in controllers], top)
                ax.set_title(info.title, loc="left", fontsize=10, color=INK_PRIMARY)
                ax.set_xticks(range(len(controllers)), controllers, rotation=45, ha="right",
                              fontsize=8, color=INK_SECONDARY)  # fmt: skip
                if k > 0:
                    ax.tick_params(axis="y", labelleft=False)
            axes[r][0].set_ylabel("Average delay per vehicle (s)", color=INK_SECONDARY,
                                  fontsize=9)  # fmt: skip
        fig.suptitle("Stress tests: average delay per vehicle (lower is better), mean and 95% CI "
                     "over the 10 test seeds.\nTop row: built on the over-capacity peak. Bottom "
                     "row: built on the light (hypothetical) demand, own scale.", x=0.01,
                     ha="left", fontsize=11, color=INK_PRIMARY)  # fmt: skip
        fig.tight_layout(rect=(0, 0, 1, 0.955))
        png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(png, dpi=200, facecolor=SURFACE)
        plt.close(fig)


def plot_emergency(
    rows: list[dict], scenarios: list[ScenarioInfo], controllers: list[str], png: Path
) -> None:
    """Emergency-vehicle delay per controller, without (solid) and with priority (hatched)."""
    with plt.style.context("default"), matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        fig, axes = plt.subplots(1, len(scenarios), figsize=(6.2 * len(scenarios), 4.6),
                                 facecolor=SURFACE, squeeze=False)  # fmt: skip
        width = 0.38
        for ax, info in zip(axes[0], scenarios, strict=True):
            _style(ax)
            cis = {name: mean_ci(emergency_values(rows, info.name, name, "mean_delay_s"))
                   for c in controllers for name in (c, c + PRIORITY)}  # fmt: skip
            top = max(ci.high for ci in cis.values())
            for k, controller in enumerate(controllers):
                pair = ((-width / 2, controller, None), (width / 2, controller + PRIORITY, "////"))
                for offset, name, hatch in pair:
                    ci = cis[name]
                    ax.bar(k + offset, ci.mean, width=width - 0.03, hatch=hatch, linewidth=0,
                           color=controller_colour(controller), edgecolor=SURFACE,
                           zorder=2)  # fmt: skip
                    ax.errorbar(k + offset, ci.mean, yerr=[[ci.mean - ci.low], [ci.high - ci.mean]],
                                fmt="none", ecolor=INK_PRIMARY, elinewidth=1.1, capsize=3,
                                zorder=3)  # fmt: skip
                    ax.text(k + offset, ci.high + top * 0.015, f"{ci.mean:,.0f}", ha="center",
                            va="bottom", fontsize=7, color=INK_PRIMARY, rotation=90)  # fmt: skip
            ax.set_xticks(range(len(controllers)), controllers, rotation=30, ha="right",
                          fontsize=8, color=INK_SECONDARY)  # fmt: skip
            ax.set_ylim(0, top * 1.25)
            ax.set_title(info.title, loc="left", fontsize=10, color=INK_PRIMARY)
        axes[0][0].set_ylabel("Emergency-vehicle delay per trip (s)", color=INK_SECONDARY,
                              fontsize=9)  # fmt: skip
        fig.legend(handles=[Patch(facecolor=NEUTRAL, label="without priority"),
                            Patch(facecolor=NEUTRAL, hatch="////", edgecolor=SURFACE,
                                  label="with the shared priority layer")],
                   frameon=False, fontsize=8.5, loc="upper left", bbox_to_anchor=(0.01, 0.92),
                   ncol=2)  # fmt: skip
        fig.suptitle("Emergency vehicles on Woodland Blvd: delay per trip (lower is better), mean "
                     "and 95% CI over the 10 test seeds; each panel has its own scale", x=0.01,
                     ha="left", fontsize=11, color=INK_PRIMARY)  # fmt: skip
        fig.tight_layout(rect=(0, 0, 1, 0.9))
        png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(png, dpi=200, facecolor=SURFACE)
        plt.close(fig)


def stress_table_markdown(summary_csv: Path, scenarios: list[str], source: str, script: str) -> str:
    """README table: mean delay (± 95% CI) per controller (rows) and scenario (columns)."""
    with summary_csv.open(encoding="utf-8", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["metric"] == "mean_delay_s"]
    cell = {(r["scenario"], r["controller"]): r for r in rows}
    controllers = list(
        dict.fromkeys(r["controller"] for r in rows if r["scenario"] == scenarios[0])
    )

    def show(scenario: str, controller: str) -> str:
        row = cell.get((scenario, controller))
        if row is None:
            return "-"
        half = (float(row["ci95_high"]) - float(row["ci95_low"])) / 2
        return f"{float(row['mean']):,.0f} ± {half:,.0f}"

    lines = [
        "| Controller | " + " | ".join(scenarios) + " |",
        "|" + "---|" * (len(scenarios) + 1),
        *(f"| {c} | " + " | ".join(show(s, c) for s in scenarios) + " |" for c in controllers),
        "",
        "Average delay per vehicle (s), mean ± 95% confidence interval over the 10 test seeds. "
        f"Source: `{source}`, written by `{script}`.",
    ]
    return "\n".join(lines)


def _verdict(ci: MeanCI, a: str, b: str, lower_better: bool = True) -> str:
    if not ci.excludes_zero:
        return "no clear difference"
    return f"{a} better" if (ci.mean < 0) == lower_better else f"{b} better"


def _interval(ci: MeanCI, digits: int = 0) -> str:
    return f"{ci.mean:+,.{digits}f} [{ci.low:+,.{digits}f}, {ci.high:+,.{digits}f}]"


def _emergency_section(
    runs: list[RunMetrics], rows: list[dict], info: ScenarioInfo, controllers: list[str]
) -> list[str]:
    """The emergency table of one scenario."""
    lines = [
        f"### {info.title}",
        "",
        "| Controller | EV delay without (s) | With priority (s) | Paired change (s) | Verdict "
        "| Of the delay: waiting to enter, without / with (s) | Trips finished, without / with "
        "| All vehicles' delay, change with priority (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    source = [r for r in runs if r.scenario == info.name]
    for c in controllers:
        p = c + PRIORITY
        without = emergency_values(rows, info.name, c, "mean_delay_s")
        with_ = emergency_values(rows, info.name, p, "mean_delay_s")
        change = paired_difference_ci(with_, without)
        wait = [sum(emergency_values(rows, info.name, n, "mean_wait_s")) / len(without)
                for n in (c, p)]  # fmt: skip
        own = {n: [r for r in rows if (r["scenario"], r["controller"]) == (info.name, n)]
               for n in (c, p)}  # fmt: skip
        done = [sum(r["finished"] for r in own[n]) for n in (c, p)]
        trips = sum(r["vehicles"] for r in own[c])
        everyone = paired_difference_ci(values(source, p, "mean_delay_s"),
                                        values(source, c, "mean_delay_s"))  # fmt: skip
        lines.append(
            f"| {c} | {mean_ci(without).mean:,.0f} ± {mean_ci(without).half_width:,.0f} | "
            f"{mean_ci(with_).mean:,.0f} ± {mean_ci(with_).half_width:,.0f} | {_interval(change)} "
            f"| {_verdict(change, 'with priority', 'without')} | {wait[0]:,.0f} / {wait[1]:,.0f} "
            f"| {done[0]} / {done[1]} of {trips} | {_interval(everyone, 1)} |"
        )
    return [*lines, ""]


def render_stress_summary(
    *,
    runs: list[RunMetrics],
    tables: dict[str, dict[tuple[str, str], MeanCI]],
    infos: list[ScenarioInfo],
    controllers: list[str],
    rl_names: list[str],
    baselines: list[str],
    emergency: list[dict],
    emergency_scenarios: list[str],
    placeholder_event: bool,
    notes: tuple[str, ...],
    inputs: dict[str, str],
    sumo_version: str,
    event: list[dict] | None = None,
) -> str:
    """Return the Markdown summary of the stress tests.

    ``runs`` holds every run, the reference peak runs (scenario "peak") included.
    ``event`` holds ``event_split_row`` rows; without them the event table is left out.
    """
    stress = [i for i in infos if i.name != "peak"]
    lines = [
        "# M5 stress test results",
        "",
        "*Generated by `scripts/m5_stress_tests.py`. Do not edit by hand: rerun the script.*",
        "",
        "> **Read this first.** The base scenario is the over-capacity peak of M3 and M4 "
        "(decision D8 in `CLAUDE.md`). The incident, event and emergency scenarios add their "
        "disturbance on top of it. The light scenarios are **hypothetical** (every flow x "
        f"{LIGHT_DEMAND_SCALE}), "
        "not calibrated: they ask whether the ranking depends on overload, and what signal "
        "priority does when the network is not gridlocked.",
    ]
    if placeholder_event:
        lines += [
            ">",
            "> **PLACEHOLDER:** the event's size is not from data (`data/events/stetson_event.csv`"
            ", DESIGN.md 13 item 5). Its results show how the controllers react to *a* surge of "
            "that size, nothing about a real Stetson event.",
        ]
    lines += [
        "",
        "## Scenarios",
        "",
        "| Scenario | What changes | Compared against |",
        "|----------|--------------|------------------|",
        *(
            f"| {i.name} | {i.description} | {'-' if i.name == 'peak' else i.reference} |"
            for i in infos
        ),
        "",
        "All controllers face the same disturbance (it is part of the scenario files), on the "
        "same 10 test seeds, with no re-tuning: the baselines are the M3 designs and the RL "
        "policies are the checkpoints chosen in M4. Peak numbers are the M3 and M4 test runs.",
        "",
        "## Average delay per vehicle (s, mean ± 95% CI)",
        "",
        "| Controller | " + " | ".join(i.name for i in infos) + " |",
        "|" + "---|" * (len(infos) + 1),
        *(
            f"| {c} | "
            + " | ".join(
                f"{tables[i.name][(c, 'mean_delay_s')].mean:,.0f} ± "
                f"{tables[i.name][(c, 'mean_delay_s')].half_width:,.0f}"
                for i in infos
            )
            + " |"
            for c in controllers
        ),
        "",
        "![Delay in every scenario](stress_delay.png)",
        "",
        "## Change against the reference scenario (s, same controller, paired by seed)",
        "",
        "Positive: the disturbance makes this controller slower; negative: faster. The reference "
        "of each scenario is in the scenario table.",
        "",
        "| Controller | " + " | ".join(f"{i.name} vs {i.reference}" for i in stress) + " |",
        "|" + "---|" * (len(stress) + 1),
        *(
            f"| {c} | "
            + " | ".join(_interval(change_against(runs, i.name, i.reference, c)) for i in stress)
            + " |"
            for c in controllers
        ),
        "",
        *(_event_section(event, runs, controllers) if event else []),
        "## Each RL run against each baseline, delay (paired, same seeds)",
        "",
        "| Scenario | " + " | ".join(f"{rl} vs {b}" for rl in rl_names for b in baselines) + " |",
        "|" + "---|" * (len(rl_names) * len(baselines) + 1),
    ]
    for i in infos:
        source = [r for r in runs if r.scenario == i.name]
        cells = []
        for rl in rl_names:
            for b in baselines:
                ci = paired_difference_ci(values(source, rl, "mean_delay_s"),
                                          values(source, b, "mean_delay_s"))  # fmt: skip
                verdict = _verdict(ci, "RL", b).replace("no clear difference", "tie")
                cells.append(f"{ci.mean:+,.0f} ({verdict})")
        lines.append(f"| {i.name} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Other metrics per scenario (mean over seeds)",
        "",
        "| Scenario | Controller | Throughput (veh/h) | Not finished or never entered "
        "| Teleports | Phase changes per signal-hour |",
        "|---|---|---|---|---|---|",
    ]
    for i in infos:
        t = tables[i.name]
        for c in controllers:
            lines.append(
                f"| {i.name} | {c} | {t[(c, 'throughput_veh_h')].mean:,.0f} | "
                f"{t[(c, 'incomplete_share')].mean:.0%} | {t[(c, 'teleports')].mean:,.0f} | "
                f"{t[(c, 'phase_changes_per_hour')].mean:,.0f} |"
            )
    lines += [
        "",
        "## Emergency vehicles, with and without the shared priority layer",
        "",
        "Six emergency vehicles (EV) per run drive Woodland Blvd end to end (2.2 km, 10 "
        "signals). Delay per trip = time waiting to enter the network + time lost after "
        "entering, averaged per seed (trips not finished by the end count with their delay so "
        "far). The priority layer is the same code for every controller "
        "(`omniflow.control.priority`). Other drivers do not pull over, so an EV stuck in a "
        "queue waits with it: the signals can only clear the queue in front of it sooner.",
        "",
    ]
    by_name = {i.name: i for i in infos}
    for name in emergency_scenarios:
        lines += _emergency_section(runs, emergency, by_name[name], controllers)
    lines += ["![Emergency vehicles](emergency.png)", ""]
    if notes:
        lines += ["## How to read these results", ""]
        lines += [f"{k}. {note}" for k, note in enumerate(notes, start=1)]
        lines.append("")
    lines += [
        "## Provenance",
        "",
        f"SUMO {sumo_version}. Input fingerprints (SHA-256, first 16 characters):",
        "",
        *(f"* `{name}`: `{value}`" for name, value in inputs.items()),
        "",
        "Per-seed values: `runs.csv`, `emergency_vehicles.csv`; every summary number: "
        "`summary.csv`.",
        "",
    ]
    return "\n".join(lines)
