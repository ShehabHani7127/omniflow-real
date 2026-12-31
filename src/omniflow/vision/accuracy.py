"""How accurate is the automatic count? Compare it with a hand count (M6).

The only honest way to know how well YOLO and ByteTrack count at a real
intersection is to count part of the same video by hand and compare. The
hand count goes in ``data/counts/hand_tally/<video name>.csv``:

    approach,movement,begin,end,vehicles,counted_by,notes
    N,through,16:40:00,16:55:00,57,owner,
    N,left,16:40:00,16:55:00,6,owner,

One row per movement and time window (any windows: 5, 10 or 15 minutes).
The clock times are the times of day shown in the video, so a window must lie
inside the video. The automatic count for the same window uses the same rule
as the counting itself: a vehicle belongs to the window in which it crossed
its approach's counting line.

Reported, per row and in total:

* the difference, automatic minus hand (negative: the video missed vehicles);
* the absolute percentage error of each movement;
* over everything, the total absolute difference divided by the hand total
  ("weighted absolute percentage error"): a vehicle missed on one movement and
  one counted twice on another do not cancel out.

The README's accuracy statement must come from this comparison, never from
the synthetic check (which has no detection errors at all).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from omniflow.vision.movements import COMPLETE, ENTERED_ONLY, EXITED_ONLY, TrackMovement
from omniflow.vision.video_setup import LEGS, VideoSetup, clock_to_seconds

TALLY_COLUMNS = ("approach", "movement", "begin", "end", "vehicles", "counted_by", "notes")
_MOVEMENTS = ("left", "through", "right", "uturn")


@dataclass(frozen=True)
class TallyRow:
    """One hand-counted movement in one time window (times in seconds after midnight)."""

    approach: str
    movement: str
    begin_s: float
    end_s: float
    vehicles: int


@dataclass(frozen=True)
class Comparison:
    """Hand and automatic count for one movement and window."""

    approach: str
    movement: str
    begin_s: float
    end_s: float
    hand: int
    automatic: int

    @property
    def difference(self) -> int:
        """Automatic minus hand."""
        return self.automatic - self.hand

    @property
    def abs_percent_error(self) -> float | None:
        """|difference| / hand, in percent (None when the hand count is 0)."""
        return 100 * abs(self.difference) / self.hand if self.hand else None


def read_tally(csv_file: Path, setup: VideoSetup, duration_s: float) -> list[TallyRow]:
    """Read and check a hand tally.

    Raises:
        ValueError: If a row names an unknown leg or movement, has a window
            outside the video, or a count that is not a whole number.
    """
    first, last = setup.start_s, setup.start_s + duration_s
    rows = []
    with csv_file.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = set(TALLY_COLUMNS[:5]) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{csv_file.name} is missing columns: {sorted(missing)}")
        for row_no, row in enumerate(reader, start=2):
            approach, movement = row["approach"].strip(), row["movement"].strip()
            if approach not in LEGS or movement not in _MOVEMENTS:
                raise ValueError(f"row {row_no}: unknown approach or movement {approach!r} "
                                 f"{movement!r}")  # fmt: skip
            begin, end = clock_to_seconds(row["begin"]), clock_to_seconds(row["end"])
            if not first <= begin < end <= last:
                raise ValueError(f"row {row_no}: window {row['begin']}-{row['end']} is not "
                                 "inside the video")  # fmt: skip
            vehicles = row["vehicles"].strip()
            if not vehicles.isdigit():
                raise ValueError(f"row {row_no}: vehicles must be a whole number")
            rows.append(TallyRow(approach, movement, begin, end, int(vehicles)))
    return rows


def compare(tally: list[TallyRow], movements: list[TrackMovement], setup: VideoSetup
            ) -> list[Comparison]:  # fmt: skip
    """The automatic count for every hand-counted movement and window."""
    result = []
    for row in tally:
        automatic = sum(
            1
            for m in movements
            if m.status == COMPLETE
            and (m.approach, m.movement) == (row.approach, row.movement)
            and row.begin_s <= setup.start_s + m.entry_s < row.end_s
        )
        result.append(Comparison(row.approach, row.movement, row.begin_s, row.end_s, row.vehicles,
                                 automatic))  # fmt: skip
    return sorted(result, key=lambda c: (c.begin_s, LEGS.index(c.approach),
                                         _MOVEMENTS.index(c.movement)))  # fmt: skip


@dataclass(frozen=True)
class AccuracySummary:
    """Totals of a comparison."""

    hand_total: int
    automatic_total: int
    abs_difference_total: int
    incomplete_tracks: int

    @property
    def weighted_abs_percent_error(self) -> float | None:
        """Total |automatic - hand| over the hand total, in percent."""
        if not self.hand_total:
            return None
        return 100 * self.abs_difference_total / self.hand_total


def summarise(comparisons: list[Comparison], movements: list[TrackMovement], setup: VideoSetup
              ) -> AccuracySummary:  # fmt: skip
    """Totals, plus the incomplete tracks inside the compared windows (a clue to misses)."""
    windows = {(c.begin_s, c.end_s) for c in comparisons}
    incomplete = sum(
        1
        for m in movements
        if m.status in (ENTERED_ONLY, EXITED_ONLY)
        and any(b <= setup.start_s + m.entry_s < e for b, e in windows)
    )
    return AccuracySummary(
        hand_total=sum(c.hand for c in comparisons),
        automatic_total=sum(c.automatic for c in comparisons),
        abs_difference_total=sum(abs(c.difference) for c in comparisons),
        incomplete_tracks=incomplete,
    )
