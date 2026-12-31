"""Turning-movement counts per 15 minutes from classified tracks (M6).

The output has exactly the columns of ``data/counts/turning_movements.csv``
(``omniflow.demand.counts.COLUMNS``), so a counted video can replace that
signal's placeholder rows, and M2's calibration reads it like a hand count.

Rules:

* A vehicle is counted in the interval in which it **entered** (crossed its
  approach's counting line, near the stop line).
* Only intervals that the video covers completely are produced: a count for
  half an interval would look like low traffic.
* Every movement the network has at that signal gets a row in every interval,
  with 0 if no vehicle made it: a real zero is a measurement too.
* A movement seen in the video that the network does **not** have (for example
  a left turn the network forbids) is kept apart and reported. It cannot be
  merged, because the network has no road for it, but it is evidence about
  the network.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from omniflow.config import MODELLED_HOUR
from omniflow.demand.counts import COLUMNS
from omniflow.vision.movements import COMPLETE, TrackMovement
from omniflow.vision.video_setup import LEGS, VideoSetup, clock_to_seconds, seconds_to_clock

#: Length of one counting interval, as in standard turning-movement counts.
INTERVAL_S = 15 * 60

_MOVEMENT_ORDER = ("left", "through", "right", "uturn")


@dataclass(frozen=True)
class IntervalCount:
    """Vehicles of one movement in one interval (times in seconds after midnight)."""

    approach: str
    movement: str
    begin_s: float
    end_s: float
    vehicles: int


def covered_intervals(
    setup: VideoSetup, duration_s: float, window: tuple[str, str] = MODELLED_HOUR
) -> list[tuple[float, float]]:
    """The 15-minute intervals of ``window`` that the video covers completely."""
    first, last = setup.start_s, setup.start_s + duration_s
    begin, end = (clock_to_seconds(t) for t in window)
    intervals = []
    t = begin
    while t + INTERVAL_S <= end + 1e-9:
        if first <= t + 1e-9 and t + INTERVAL_S <= last + 1e-9:
            intervals.append((t, t + INTERVAL_S))
        t += INTERVAL_S
    return intervals


def interval_counts(
    movements: list[TrackMovement],
    setup: VideoSetup,
    intervals: list[tuple[float, float]],
    expected: set[tuple[str, str]],
) -> tuple[list[IntervalCount], list[IntervalCount]]:
    """Count complete tracks per movement and interval.

    Args:
        movements: Classified tracks (``movements.track_movements``).
        setup: The video's setup (for its clock).
        intervals: The intervals to count (``covered_intervals``).
        expected: (approach, movement) pairs the network has at this signal.

    Returns:
        The counts of expected movements (zeros included), then the counts of
        movements the network does not have (only where vehicles were seen).
    """
    tally: Counter[tuple[str, str, float]] = Counter()
    for m in movements:
        if m.status != COMPLETE:
            continue
        clock = setup.start_s + m.entry_s
        for begin, end in intervals:
            if begin <= clock < end:
                tally[(m.approach, m.movement, begin)] += 1
    seen = {(a, mv) for a, mv, _ in tally}

    def ordered(pairs: set[tuple[str, str]]) -> list[tuple[str, str]]:
        return sorted(pairs, key=lambda p: (LEGS.index(p[0]), _MOVEMENT_ORDER.index(p[1])))

    known = [
        IntervalCount(a, mv, begin, end, tally[(a, mv, begin)])
        for a, mv in ordered(expected)
        for begin, end in intervals
    ]
    unknown = [
        IntervalCount(a, mv, begin, end, tally[(a, mv, begin)])
        for a, mv in ordered(seen - expected)
        for begin, end in intervals
        if tally[(a, mv, begin)]
    ]
    return known, unknown


def count_rows(
    counts: list[IntervalCount],
    *,
    setup: VideoSetup,
    intersection: str,
    source: str,
    holdout: dict[tuple[str, str], bool] | None = None,
    notes: str = "",
) -> list[dict]:
    """Rows in the format of ``data/counts/turning_movements.csv``."""
    holdout = holdout or {}
    return [
        {
            "count_id": f"tmc-{setup.signal_no:02d}-{c.approach}-{c.movement}",
            "signal_no": setup.signal_no,
            "intersection": intersection,
            "approach": c.approach,
            "movement": c.movement,
            "begin": seconds_to_clock(c.begin_s),
            "end": seconds_to_clock(c.end_s),
            "vehicles": c.vehicles,
            "count_date": setup.count_date,
            "source": source,
            "is_placeholder": "false",
            "holdout": "true" if holdout.get((c.approach, c.movement), False) else "false",
            "notes": notes,
        }
        for c in counts
    ]


def write_count_rows(rows: list[dict], csv_file: Path) -> None:
    """Write count rows with the turning-movement columns."""
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_count_rows(csv_file: Path) -> list[dict]:
    """Read rows written by ``write_count_rows`` (or the turning-movement file)."""
    with csv_file.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def holdout_flags(rows: list[dict], signal_no: int) -> dict[tuple[str, str], bool]:
    """The holdout flag of every movement of one signal in existing rows."""
    return {
        (r["approach"], r["movement"]): r["holdout"].strip().lower() == "true"
        for r in rows
        if int(r["signal_no"]) == signal_no
    }


def merge_signal_rows(existing: list[dict], signal_no: int, new: list[dict]) -> list[dict]:
    """Replace every row of one signal with new rows, keeping the others in order.

    The new rows go where that signal's first row was (at the end if it had
    none). The caller must check the result with
    ``omniflow.demand.counts.read_turning_counts`` before writing it.
    """
    merged, placed = [], False
    for row in existing:
        if int(row["signal_no"]) != signal_no:
            merged.append(row)
        elif not placed:
            merged.extend(new)
            placed = True
    if not placed:
        merged.extend(new)
    return merged
