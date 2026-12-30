"""Milestone 6: count turning movements in an intersection video.

Run from the repository root (the vision extra is needed for ``track`` and
``draw``; add ``--extra rl`` too if it is installed, or uv removes it)::

    uv sync --extra rl --extra vision
    uv run --extra rl --extra vision python scripts/m6_count_video.py draw NAME
    uv run --extra rl --extra vision python scripts/m6_count_video.py track NAME
    uv run --extra rl --extra vision python scripts/m6_count_video.py count NAME
    uv run --extra rl --extra vision python scripts/m6_count_video.py count NAME --merge

``NAME`` is the name of a setup file ``data/video_setup/NAME.json`` that
describes one video in ``data/videos/`` (see ``omniflow.vision.video_setup``).
A path to a setup file works too. The steps:

1. ``draw`` saves one frame with a pixel grid on it
   (``results/raw/m6_vision/NAME/setup_check.png``, never committed). Before
   the setup file exists, pass ``--video FILE`` and read the pixel positions
   of the counting lines off the grid; afterwards, run it again to check the
   lines drawn from the setup file.
2. ``track`` runs YOLO + ByteTrack over the whole video and saves the vehicle
   tracks to ``results/raw/m6_vision/NAME/``. Try ``--max-seconds 60`` first:
   the time it takes tells how long the whole video will take on your
   computer.
3. ``count`` turns the tracks into 15-minute turning-movement counts in
   ``results/m6_vision/NAME/`` (``counts.csv``, ``movements.csv``,
   ``summary.md``). If ``data/counts/hand_tally/NAME.csv`` exists, the
   summary compares it with the automatic count (``accuracy.csv``).
   ``--merge`` also replaces the signal's rows in
   ``data/counts/turning_movements.csv``, but only if the video covers the
   whole modelled hour (16:30-17:30) and the merged file passes every rule of
   ``omniflow.demand.counts``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import sumolib

from omniflow.demand.counts import read_turning_counts
from omniflow.demand.locations import signal_movements
from omniflow.network.inventory import read_signal_inventory
from omniflow.paths import (
    DELAND_NET,
    HAND_TALLY_DIR,
    M6_RESULTS_DIR,
    REPO_ROOT,
    RESULTS_DIR,
    TURNING_MOVEMENTS_CSV,
    VIDEO_DIR,
    VIDEO_SETUP_DIR,
)
from omniflow.vision.accuracy import compare, read_tally, summarise
from omniflow.vision.counting import (
    count_rows,
    covered_intervals,
    holdout_flags,
    interval_counts,
    merge_signal_rows,
    read_count_rows,
    write_count_rows,
)
from omniflow.vision.movements import track_movements
from omniflow.vision.report import (
    render_video_summary,
    write_accuracy_csv,
    write_movements_csv,
)
from omniflow.vision.tracks import read_track_info, read_tracks, write_track_info, write_tracks
from omniflow.vision.video_setup import read_video_setup

RAW_DIR = RESULTS_DIR / "raw" / "m6_vision"


def setup_path(text: str) -> str:
    """A setup file's path, from its path or just its name."""
    return text if text.endswith(".json") else str(VIDEO_SETUP_DIR / f"{text}.json")


def _video(args: argparse.Namespace, setup_video: str) -> Path:
    video = Path(args.video) if args.video else VIDEO_DIR / setup_video
    if not video.exists():
        raise SystemExit(f"Video not found: {video} (put it in data/videos/ or pass --video)")
    return video


def cmd_draw(args: argparse.Namespace) -> int:
    """Save one frame with a pixel grid (and the counting lines, once they exist)."""
    from omniflow.vision.detect import draw_setup

    setup_file = Path(args.setup)
    setup = read_video_setup(setup_file) if setup_file.exists() else None
    if setup is None and not args.video:
        raise SystemExit(f"{setup_file} does not exist yet: pass --video to see a frame with a "
                         "pixel grid, then write the setup file")  # fmt: skip
    out = RAW_DIR / setup_file.stem / "setup_check.png"
    draw_setup(_video(args, setup.video if setup else ""), setup, out, at_s=args.at)
    what = "the grid and the lines" if setup else "the pixel grid"
    print(f"  Saved {out} (check {what}; this picture stays on your computer)")
    return 0


def cmd_track(args: argparse.Namespace) -> int:
    """Detect and track vehicles; save the tracks."""
    from omniflow.vision.detect import track_video

    setup = read_video_setup(Path(args.setup))
    video = _video(args, setup.video)
    out_dir = RAW_DIR / Path(args.setup).stem
    print(f"  Tracking vehicles in {video.name} ...")

    def show(share: float) -> None:
        print(f"    {100 * share:5.1f}% of the video", flush=True)

    points, info = track_video(
        video, stride=args.stride, max_seconds=args.max_seconds, progress=show
    )
    n = write_tracks(points, out_dir / "tracks.csv")
    write_track_info(info, out_dir / "tracks.json")
    print(f"  {n} track points from {len({p.track_id for p in points})} tracks in "
          f"{info['processing_s']:.0f} s -> {out_dir / 'tracks.csv'}")  # fmt: skip
    return 0


def cmd_count(args: argparse.Namespace) -> int:
    """Turn saved tracks into counts, a summary and (optionally) merged rows."""
    setup_file = Path(args.setup)
    name = setup_file.stem
    setup = read_video_setup(setup_file)
    raw = RAW_DIR / name
    if not (raw / "tracks.csv").exists():
        raise SystemExit(f"No tracks yet: run the track step first ({raw / 'tracks.csv'})")
    info = read_track_info(raw / "tracks.json")
    movements = track_movements(read_tracks(raw / "tracks.csv"), setup)

    net = sumolib.net.readNet(str(DELAND_NET))
    signals = read_signal_inventory(DELAND_NET)
    signal = next((s for s in signals if s.signal_no == setup.signal_no), None)
    if signal is None:
        raise SystemExit(f"Signal #{setup.signal_no} is not in the M1 inventory")
    expected = {(m.approach, m.movement) for m in signal_movements(net, signal.tls_id)}
    duration = info.get("processed_until_s", info["duration_s"])
    intervals = covered_intervals(setup, duration)
    known, unknown = interval_counts(movements, setup, intervals, expected)
    existing = read_count_rows(TURNING_MOVEMENTS_CSV) if TURNING_MOVEMENTS_CSV.exists() else []
    source = f"video {setup.video} (YOLO + ByteTrack, scripts/m6_count_video.py)"
    rows = count_rows(known, setup=setup, intersection=signal.name, source=source,
                      holdout=holdout_flags(existing, setup.signal_no))  # fmt: skip

    out = M6_RESULTS_DIR / name
    write_count_rows(rows, out / "counts.csv")
    write_count_rows(
        count_rows(unknown, setup=setup, intersection=signal.name, source=source,
                   notes="movement not in the network"),
        out / "not_in_network.csv",
    )  # fmt: skip
    write_movements_csv(movements, setup, out / "movements.csv")

    comparisons = accuracy = None
    tally = HAND_TALLY_DIR / f"{name}.csv"
    if tally.exists():
        comparisons = compare(read_tally(tally, setup, duration), movements, setup)
        accuracy = summarise(comparisons, movements, setup)
        write_accuracy_csv(comparisons, out / "accuracy.csv")
    summary = render_video_summary(
        setup=setup, info=info, intersection=signal.name, movements=movements, known=known,
        unknown=unknown, comparisons=comparisons, accuracy=accuracy,
    )  # fmt: skip
    (out / "summary.md").write_text(summary, encoding="utf-8", newline="\n")
    print(f"  Counts and summary: {out.relative_to(REPO_ROOT).as_posix()}/")

    if args.merge:
        if len(intervals) != 4:
            print("  NOT merged: the video must cover the whole hour 16:30-17:30 "
                  f"(it covers {len(intervals)} of 4 intervals)")  # fmt: skip
            return 1
        merged = merge_signal_rows(existing, setup.signal_no, rows)
        trial = out / "turning_movements_trial.csv"
        write_count_rows(merged, trial)
        read_turning_counts(trial, net, signals)  # raises with the reason if a rule is broken
        write_count_rows(merged, TURNING_MOVEMENTS_CSV)
        trial.unlink()
        print(f"  Merged signal #{setup.signal_no} into "
              f"{TURNING_MOVEMENTS_CSV.relative_to(REPO_ROOT).as_posix()}")  # fmt: skip
    return 0


def main() -> int:
    """Parse the command line and run one step."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    for name, helptext in (("draw", "check the counting lines"), ("track", "detect and track"),
                           ("count", "turn tracks into counts")):  # fmt: skip
        step = steps.add_parser(name, help=helptext)
        step.add_argument("setup", type=setup_path, help="NAME of data/video_setup/NAME.json")
        if name in ("draw", "track"):
            step.add_argument("--video", help="video file (default: data/videos/<video>)")
        if name == "draw":
            step.add_argument("--at", type=float, default=0.0, help="seconds into the video")
        if name == "track":
            step.add_argument("--stride", type=int, help="process every n-th frame")
            step.add_argument("--max-seconds", type=float, help="only the first part")
        if name == "count":
            step.add_argument(
                "--merge", action="store_true", help="put the counts into turning_movements.csv"
            )
    args = parser.parse_args()
    print(f"OmniFlow M6: {args.step}")
    return {"draw": cmd_draw, "track": cmd_track, "count": cmd_count}[args.step](args)


if __name__ == "__main__":
    sys.exit(main())
