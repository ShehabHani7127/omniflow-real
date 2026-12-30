"""How one intersection video is counted: its counting lines and its clock (M6).

Every video gets a small JSON file in ``data/video_setup/`` (committed; the
video itself is not). It says:

* which signal the video shows (the number from the M1 inventory) and on
  which date it was filmed;
* the wall-clock time of the first frame, so a moment in the video becomes a
  time of day ("16:41:07");
* one **counting line** per leg of the intersection, drawn across the whole
  road (both directions) a little before the stop line, as two pixel points;
* one pixel inside the intersection (``centre``). It tells the two sides of
  every line apart: crossing a line towards the centre means "entering from
  this leg", crossing it away from the centre means "leaving by this leg".

Legs are named by compass direction: the "N" leg is the road that leaves the
intersection towards the north, so vehicles on it that drive in come *from the
north* (approach "N", as in ``data/counts/turning_movements.csv``).

Example (pixel coordinates; x to the right, y down)::

    {
        "video": "signal14_2027-01-20.mp4",
        "signal_no": 14,
        "count_date": "2027-01-20",
        "start_clock": "16:25:00",
        "centre": [640, 360],
        "lines": {
            "N": [[560, 180], [720, 180]],
            "S": [[560, 540], [720, 540]],
            "E": [[820, 300], [820, 420]],
            "W": [[460, 300], [460, 420]],
        },
        "notes": "camera on the NE corner, 3rd floor",
    }

(JSON allows no comma after the last item of a list or object.)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

#: Compass legs in clockwise order (the order matters for left and right).
LEGS = ("N", "E", "S", "W")

Point = tuple[float, float]

_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clock_to_seconds(clock: str) -> float:
    """Turn "HH:MM" or "HH:MM:SS" into seconds after midnight.

    Raises:
        ValueError: If the text is not a valid time of day.
    """
    match = _CLOCK.match(clock.strip())
    if not match:
        raise ValueError(f"not a time of day (HH:MM or HH:MM:SS): {clock!r}")
    hours, minutes = int(match.group(1)), int(match.group(2))
    seconds = float(match.group(3) or 0)
    if hours > 23 or minutes > 59 or seconds >= 60:
        raise ValueError(f"not a time of day: {clock!r}")
    return hours * 3600 + minutes * 60 + seconds


def seconds_to_clock(seconds: float, with_seconds: bool = False) -> str:
    """Turn seconds after midnight into "HH:MM" (or "HH:MM:SS")."""
    whole = round(seconds)
    text = f"{whole // 3600:02d}:{whole % 3600 // 60:02d}"
    return f"{text}:{whole % 60:02d}" if with_seconds else text


def side(point: Point, a: Point, b: Point) -> float:
    """Which side of the line through a and b a point is on (the sign tells).

    This is the 2D cross product of (b - a) and (point - a): positive on one
    side, negative on the other, zero exactly on the line.
    """
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


@dataclass(frozen=True)
class CountingLine:
    """A line drawn across one leg of the intersection, in pixels."""

    leg: str
    a: Point
    b: Point


@dataclass(frozen=True)
class VideoSetup:
    """Everything needed to turn one video's vehicle tracks into counts.

    Attributes:
        video: File name of the video inside ``data/videos/``.
        signal_no: Signal number from the M1 inventory.
        count_date: Date of filming, YYYY-MM-DD.
        start_clock: Wall-clock time of the first frame, HH:MM:SS.
        centre: A pixel inside the intersection.
        lines: One counting line per leg that the video shows.
        notes: Free text (camera position, weather, anything unusual).
    """

    video: str
    signal_no: int
    count_date: str
    start_clock: str
    centre: Point
    lines: tuple[CountingLine, ...]
    notes: str = ""

    @property
    def start_s(self) -> float:
        """The first frame's time, in seconds after midnight."""
        return clock_to_seconds(self.start_clock)

    def check(self) -> None:
        """Raise ``ValueError`` if the setup cannot work.

        Checks: a valid date and clock; at least two legs, each named once and
        each a compass leg; no line of zero length; the centre not on a line.
        """
        if not _DATE.match(self.count_date):
            raise ValueError(f"count_date must be YYYY-MM-DD, got {self.count_date!r}")
        clock_to_seconds(self.start_clock)
        legs = [line.leg for line in self.lines]
        if len(legs) < 2:
            raise ValueError("a video needs counting lines on at least two legs")
        if len(set(legs)) != len(legs) or not set(legs) <= set(LEGS):
            raise ValueError(f"legs must be distinct and among {LEGS}, got {legs}")
        for line in self.lines:
            if line.a == line.b:
                raise ValueError(f"the {line.leg} line has zero length")
            if side(self.centre, line.a, line.b) == 0:
                raise ValueError(f"the centre lies on the {line.leg} line; move it inside")


def read_video_setup(path: Path) -> VideoSetup:
    """Read and check a video setup file (see the module docstring for the format)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    unknown = sorted(set(data["lines"]) - set(LEGS))
    if unknown:
        raise ValueError(f"{path.name}: legs must be N, E, S or W, not {unknown}")
    lines = tuple(
        CountingLine(leg, (float(a[0]), float(a[1])), (float(b[0]), float(b[1])))
        for leg, (a, b) in sorted(data["lines"].items(), key=lambda item: LEGS.index(item[0]))
    )
    setup = VideoSetup(
        video=data["video"],
        signal_no=int(data["signal_no"]),
        count_date=data["count_date"],
        start_clock=data["start_clock"],
        centre=(float(data["centre"][0]), float(data["centre"][1])),
        lines=lines,
        notes=data.get("notes", ""),
    )
    setup.check()
    return setup


def write_video_setup(setup: VideoSetup, path: Path) -> None:
    """Write a setup file that ``read_video_setup`` reads back unchanged."""
    setup.check()
    data = {
        "video": setup.video,
        "signal_no": setup.signal_no,
        "count_date": setup.count_date,
        "start_clock": setup.start_clock,
        "centre": list(setup.centre),
        "lines": {line.leg: [list(line.a), list(line.b)] for line in setup.lines},
        "notes": setup.notes,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
