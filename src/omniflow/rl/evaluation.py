"""Choose checkpoints on the validation seeds, then report RL against the baselines.

The protocol (DESIGN.md 9.1):

1. Every saved checkpoint of every training run is simulated on the
   **validation** seeds. Per run, the checkpoint with the lowest mean delay is
   chosen. (The baselines also run on the validation seeds, for comparison.)
2. The chosen checkpoint of each run is simulated **once** on the **test**
   seeds, through the same runner and the same metrics as the baselines.
3. Every training run is reported, not only the best one.

This module has no PyTorch import: the policy is loaded inside the worker
processes by ``omniflow.rl.controller``.
"""

from __future__ import annotations

import csv
import functools
import re
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from omniflow.metrics.core import RunMetrics
from omniflow.metrics.report import (
    AXIS,
    GENERATED_NOTE,
    INK_PRIMARY,
    INK_SECONDARY,
    SURFACE,
    controller_colour,
    fingerprint,
    values,
)
from omniflow.metrics.stats import MeanCI
from omniflow.rl.controller import make_policy_controller
from omniflow.runner import ControllerFactory

_CHECKPOINT = re.compile(r"checkpoint_(\d+)\.zip$")


@dataclass(frozen=True)
class Checkpoint:
    """One saved policy: training run, agent-steps trained, file."""

    run: int
    steps: int
    path: Path

    @property
    def name(self) -> str:
        """Controller name during validation, for example "rl-run0@250000"."""
        return f"rl-run{self.run}@{self.steps}"


def find_checkpoints(models_dir: Path) -> list[Checkpoint]:
    """Every ``run<N>/checkpoint_<steps>.zip`` below ``models_dir``, sorted."""
    found = []
    for path in models_dir.glob("run*/checkpoint_*.zip"):
        match = _CHECKPOINT.search(path.name)
        run = int(path.parent.name.removeprefix("run"))
        if match:
            found.append(Checkpoint(run, int(match.group(1)), path))
    return sorted(found, key=lambda c: (c.run, c.steps))


def policy_factory(net_file: Path, checkpoint: Path, name: str) -> ControllerFactory:
    """A picklable factory for a policy controller (built inside the worker)."""
    return functools.partial(make_policy_controller, net_file, checkpoint, name)


def mean_delay(runs: list[RunMetrics], controller: str) -> float:
    """Mean delay of one controller over its runs."""
    chosen = values(runs, controller, "mean_delay_s")
    return sum(chosen) / len(chosen)


def select_checkpoints(
    validation_runs: list[RunMetrics], checkpoints: list[Checkpoint]
) -> dict[int, tuple[Checkpoint, float]]:
    """Per training run, the checkpoint with the lowest mean validation delay.

    Ties go to the earlier checkpoint (less training).
    """
    best: dict[int, tuple[Checkpoint, float]] = {}
    for checkpoint in checkpoints:
        delay = mean_delay(validation_runs, checkpoint.name)
        if checkpoint.run not in best or delay < best[checkpoint.run][1] - 1e-9:
            best[checkpoint.run] = (checkpoint, delay)
    return best


def read_selection(csv_file: Path, root: Path) -> dict[int, tuple[Checkpoint, float]]:
    """Read ``selected_checkpoints.csv`` back: run -> (checkpoint, mean validation delay)."""
    selection = {}
    with csv_file.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            run = int(row["run"])
            checkpoint = Checkpoint(run, int(row["agent_steps"]), root / row["checkpoint"])
            selection[run] = (checkpoint, float(row["mean_validation_delay_s"]))
    return selection


def identical_behaviour(runs: list[RunMetrics], names: list[str]) -> list[list[str]]:
    """Groups of controllers whose results are identical on every seed.

    Two policies that choose the same action in every state the simulation
    reaches produce exactly the same simulation, so equal results on every
    seed (to the last stored digit) show they behave the same in practice,
    even if their networks differ.
    """
    groups: dict[tuple, list[str]] = {}
    for name in names:
        rows = sorted((r for r in runs if r.controller == name), key=lambda r: r.seed)
        key = tuple((r.seed, r.cohort, r.finished, r.mean_delay_s, r.throughput_veh_h)
                    for r in rows)  # fmt: skip
        groups.setdefault(key, []).append(name)
    return [group for group in groups.values() if len(group) > 1]


def write_selection_csv(
    selection: dict[int, tuple[Checkpoint, float]], csv_file: Path, root: Path
) -> None:
    """Write which checkpoint each run uses, and its mean validation delay."""
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["run", "agent_steps", "checkpoint", "mean_validation_delay_s"])
        for run in sorted(selection):
            checkpoint, delay = selection[run]
            writer.writerow([run, checkpoint.steps, checkpoint.path.relative_to(root).as_posix(),
                             round(delay, 2)])  # fmt: skip


#: Demand scale at which training returns are compared (middle of 0.6-1.0).
REFERENCE_SCALE = 0.8


def training_progress(episodes_csv: Path, parts: int = 4) -> list[float]:
    """Mean episode return in each quarter of training, adjusted to one demand scale.

    Every training episode has its own random demand scale, and heavier
    traffic means a more negative return, so raw returns are noisy. Within
    each quarter of training, a straight line is fitted to return against
    scale and read at REFERENCE_SCALE. Higher (less negative) is better.
    """
    with episodes_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    progress = []
    for chunk in np.array_split(np.arange(len(rows)), parts):
        scale = np.array([float(rows[i]["scale"]) for i in chunk])
        returns = np.array([float(rows[i]["mean_return"]) for i in chunk])
        slope, intercept = np.polyfit(scale, returns, 1)
        progress.append(float(slope * REFERENCE_SCALE + intercept))
    return progress


def plot_learning_curves(
    validation_runs: list[RunMetrics],
    checkpoints: list[Checkpoint],
    baselines: list[str],
    png: Path,
) -> None:
    """Mean validation delay of every checkpoint against training, baselines as lines."""
    markers = ("o", "s", "^", "D")
    dashes = ("-", "--", ":", "-.")
    with plt.style.context("default"), matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        fig, ax = plt.subplots(figsize=(8.5, 4.6), facecolor=SURFACE)
        ax.set_facecolor(SURFACE)
        runs = sorted({c.run for c in checkpoints})
        right = max(c.steps for c in checkpoints)
        for baseline in baselines:
            level = mean_delay(validation_runs, baseline)
            ax.hlines(level, 0, right * 1.02, color=controller_colour(baseline), linewidth=2,
                      zorder=1)  # fmt: skip
            ax.text(right * 1.04, level, baseline, va="center", fontsize=9, color=INK_PRIMARY)
        for k, run in enumerate(runs):
            points = [c for c in checkpoints if c.run == run]
            xs = [c.steps for c in points]
            ys = [mean_delay(validation_runs, c.name) for c in points]
            ax.plot(xs, ys, color=controller_colour("rl"), linewidth=2, zorder=3,
                    linestyle=dashes[k % len(dashes)], marker=markers[k % len(markers)],
                    markersize=8,
                    markeredgecolor=SURFACE, markeredgewidth=2, label=f"RL run {run}")  # fmt: skip
        ax.set_xlabel("Training (agent-steps)", color=INK_SECONDARY, fontsize=9.5)
        ax.set_ylabel("Mean delay on validation seeds (s)", color=INK_SECONDARY, fontsize=9.5)
        ax.set_xlim(0, right * 1.22)
        ax.tick_params(colors=INK_SECONDARY, labelsize=8.5)
        ax.set_xticks([x * right / 4 for x in range(5)])
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(AXIS)
        # The legend sits in a row above the plot, where it cannot cover data.
        ax.legend(frameon=False, fontsize=9, loc="lower left", bbox_to_anchor=(0, 1.0),
                  ncol=len(runs), handlelength=3)  # fmt: skip
        ax.set_title("RL checkpoints against the baselines, validation seeds (lower is better)",
                     loc="left", fontsize=11, fontweight="bold", color=INK_PRIMARY,
                     pad=26)  # fmt: skip
        fig.tight_layout()
        png.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(png, dpi=200, facecolor=SURFACE)
        plt.close(fig)


def render_rl_summary(
    *,
    runs: list[RunMetrics],
    controllers: list[str],
    table: dict[tuple[str, str], MeanCI],
    comparison_rows: list[tuple],
    selection: dict[int, tuple[Checkpoint, float]],
    seeds: tuple[int, ...],
    validation_seeds: tuple[int, ...],
    settings: dict,
    progress: dict[int, list[float]],
    same_behaviour: list[list[str]],
    notes: tuple[str, ...] = (),
    inputs: dict[str, Path],
    sumo_version: str,
    root: Path,
) -> str:
    """Return the Markdown summary of the RL evaluation."""

    def cell(controller: str, metric: str, digits: int) -> str:
        ci = table[(controller, metric)]
        return f"{ci.mean:,.{digits}f} ± {ci.half_width:,.{digits}f}"

    ppo = settings["ppo"]
    verdicts = [row for row in comparison_rows if row[2] == "mean_delay_s"]
    lines = [
        "# M4 reinforcement learning results",
        "",
        GENERATED_NOTE.replace("run_baselines.py", "m4_evaluate_rl.py"),
        "",
        "> **Read this first.** Same scenario as M3: the peak demand is **over capacity**",
        "> (decision D8 in `CLAUDE.md`), so most vehicles do not finish and every delay is a",
        "> lower bound. These numbers describe heavy overload, not normal peak traffic, and",
        "> they compare against textbook baselines, not against what DeLand runs today",
        "> (DESIGN.md 6.5).",
        "",
        "## Setup",
        "",
        "* One agent per signal, one shared PPO policy (parameter sharing). Every 5 s each "
        "agent keeps or switches to the next phase; the same phases, yellow, all-red, "
        "minimum and maximum green as the baselines; the same 100 m sensing zones as "
        "max-pressure.",
        f"* Training budget, fixed in advance: {settings['budget_agent_steps']:,} agent-steps per "
        f"run; {len(selection)} independent training runs; "
        f"{settings['hyperparameter_settings_tried']} hyperparameter setting tried.",
        f"* PPO: n_steps {ppo['n_steps']}, batch {ppo['batch_size']}, epochs {ppo['n_epochs']}, "
        f"learning rate {ppo['learning_rate']}, gamma {ppo['gamma']}, GAE lambda "
        f"{ppo['gae_lambda']}, clip {ppo['clip_range']}, entropy {ppo['ent_coef']}, network "
        f"{ppo['net_arch']}.",
        f"* Training episodes: training seeds from 1000 up, SUMO's `--scale` set to a random "
        f"factor between {settings['demand_scale_range'][0]} and "
        f"{settings['demand_scale_range'][1]} per episode. SUMO always keeps the first vehicle "
        "of every flow, so on this demand the factor 0.6 kept 75% to 76% of the vehicles, not "
        "60% (measured in M5: `results/m5_stress/sumo_scale_check.csv`). "
        "Evaluation: unscaled demand.",
        f"* Checkpoint chosen per run on the validation seeds "
        f"({', '.join(map(str, validation_seeds))}); test seeds "
        f"({', '.join(map(str, seeds))}) used once. Baseline numbers are the M3 runs "
        "(same runner, same metrics, same vehicles per seed: checked).",
        f"* SUMO {sumo_version}. Input fingerprints (SHA-256, first 16 characters):",
        *(f"  * `{name}`: `{fingerprint(path)}`" for name, path in inputs.items()),
        "",
        "## Training",
        "",
        "Mean episode return (higher is better) in each quarter of training, adjusted to "
        f"demand scale {REFERENCE_SCALE} by a straight-line fit of return against scale "
        "within the quarter (episodes have random demand scales). From each run's "
        "`episodes.csv`.",
        "",
        "| Run | 1st quarter | 2nd | 3rd | 4th |",
        "|-----|-------------|-----|-----|-----|",
        *(
            f"| {run} | " + " | ".join(f"{v:,.1f}" for v in progress[run]) + " |"
            for run in sorted(progress)
        ),
        "",
        "## Chosen checkpoints",
        "",
        "| Run | Agent-steps | Mean validation delay (s) |",
        "|-----|-------------|---------------------------|",
        *(
            f"| {run} | {selection[run][0].steps:,} | {selection[run][1]:,.0f} |"
            for run in sorted(selection)
        ),
        "",
        "![Learning curves](learning_curves.png)",
        "",
        *(
            [
                "Checkpoints with identical results on every validation seed (they choose the "
                "same action in every state the simulations reach):",
                "",
                *(f"* {', '.join(group)}" for group in same_behaviour),
                "",
            ]
            if same_behaviour
            else []
        ),
        "## Results on the test seeds (mean ± 95% confidence interval)",
        "",
        "| Controller | Delay per vehicle (s) | Queue per signal lane (veh) | Throughput (veh/h) "
        "| CO2 per vehicle (g) | Not finished or never entered |",
        "|---|---|---|---|---|---|",
        *(
            f"| {c} | {cell(c, 'mean_delay_s', 0)} | {cell(c, 'mean_queue_veh', 2)} | "
            f"{cell(c, 'throughput_veh_h', 0)} | {cell(c, 'co2_g_per_veh', 0)} | "
            f"{table[(c, 'incomplete_share')].mean:.0%} |"
            for c in controllers
        ),
        "",
        "![Results](rl_results.png)",
        "",
        "## How the controllers used green time",
        "",
        "| Controller | Phase changes per signal and hour | Main-road green share (corridor) |",
        "|------------|-----------------------------------|----------------------------------|",
        *(
            f"| {c} | {cell(c, 'phase_changes_per_hour', 0)} | "
            f"{table[(c, 'main_green_share')].mean:.0%} |"
            for c in controllers
        ),
        "",
        "## Delay: each RL run against each baseline (paired, same seeds)",
        "",
        "| RL run | Baseline | Mean difference (s) | 95% interval | Verdict |",
        "|--------|----------|---------------------|--------------|---------|",
        *(
            f"| {a} | {b} | {ci.mean:,.1f} | [{ci.low:,.1f}, {ci.high:,.1f}] | {verdict} |"
            for a, b, _, _, _, ci, verdict in verdicts
        ),
        "",
        *(
            [
                "## How to read these results",
                "",
                *(f"{k}. {note}" for k, note in enumerate(notes, start=1)),
                "",
            ]
            if notes
            else []
        ),
        "Every metric's comparison: `comparisons.csv`. Per-seed values: `runs.csv` (RL) and "
        "`results/m3_baselines/runs.csv` (baselines). Validation runs: `validation_runs.csv`. "
        f"Training logs and settings: `{(root / 'results/models/m4').relative_to(root).as_posix()}"
        "/run<N>/`.",
        "",
    ]
    return "\n".join(lines)
