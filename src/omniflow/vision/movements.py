"""From a vehicle's track to its turning movement (M6).

A *track* is one vehicle followed through the video: its position (in pixels)
at a series of moments. Between two moments the vehicle moved along a short
straight piece; if that piece crosses a counting line, the vehicle crossed
that line, towards the intersection's centre (it **entered** from that leg) or
away from it (it **left** by that leg).

The movement of a track:

* approach = the leg of its **first** entering crossing;
* exit = the leg of its **last** leaving crossing after that;
* turn = from the two legs' compass order: the next leg clockwise is a left
  turn, the opposite leg is straight through, the next leg anticlockwise is a
  right turn, the same leg is a U-turn.

Why first and last: a detection box jitters by a few pixels, so a track that
stops on a line can cross it back and forth. Taking the first entry and the
last exit makes such wobbles harmless.

A track with an entry but no exit (the tracker lost the vehicle, or the
video ended) or an exit but no entry (the tracker picked it up late) is not
counted. Their numbers are reported, because they show how well tracking
worked.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

from omniflow.vision.video_setup import LEGS, Point, VideoSetup, side

COMPLETE = "complete"
ENTERED_ONLY = "entered only"
EXITED_ONLY = "exited only"
NO_CROSSING = "no crossing"
STATUSES = (COMPLETE, ENTERED_ONLY, EXITED_ONLY, NO_CROSSING)


@dataclass(frozen=True)
class TrackPoint:
    """Where one tracked vehicle was at one moment.

    Attributes:
        track_id: The tracker's number for this vehicle.
        time_s: Seconds since the first frame of the video.
        x: Horizontal pixel position (the bottom middle of the vehicle's box,
            the point closest to the road).
        y: Vertical pixel position (down is positive, as in images).
        label: What the detector saw ("car", "truck", "bus", "motorcycle").
    """

    track_id: int
    time_s: float
    x: float
    y: float
    label: str = "car"


@dataclass(frozen=True)
class Crossing:
    """A track crossing one counting line."""

    leg: str
    inward: bool
    time_s: float


@dataclass(frozen=True)
class TrackMovement:
    """What one track did at the intersection.

    Attributes:
        track_id: The tracker's number.
        label: The detector's most frequent label for the track.
        status: One of ``STATUSES``.
        approach: Leg it came from ("" if it never entered).
        exit_leg: Leg it left by ("" if it never left).
        movement: "left", "through", "right", "uturn", or "" if not complete.
        entry_s: Seconds since the first frame when it entered (or left, for
            "exited only"; or its first moment, for "no crossing").
    """

    track_id: int
    label: str
    status: str
    approach: str
    exit_leg: str
    movement: str
    entry_s: float


def crossing_fraction(p: Point, q: Point, a: Point, b: Point) -> float | None:
    """Where the step from p to q crosses the segment a-b, as a fraction of the step.

    Returns None if they do not cross. A point exactly on a line counts as
    being on its positive side, so touching a line and turning back is not a
    crossing, and a step that only touches is never counted twice.
    """
    sp, sq = side(p, a, b), side(q, a, b)
    if (sp >= 0) == (sq >= 0):
        return None
    if (side(a, p, q) >= 0) == (side(b, p, q) >= 0):
        return None  # the step passes beside the segment, not through it
    return sp / (sp - sq)


def track_crossings(points: list[TrackPoint], setup: VideoSetup) -> list[Crossing]:
    """Every counting-line crossing of one track, in time order."""
    found = []
    for p, q in pairwise(points):
        for line in setup.lines:
            fraction = crossing_fraction((p.x, p.y), (q.x, q.y), line.a, line.b)
            if fraction is None:
                continue
            inside = side(setup.centre, line.a, line.b) >= 0
            inward = (side((q.x, q.y), line.a, line.b) >= 0) == inside
            found.append(Crossing(line.leg, inward, p.time_s + fraction * (q.time_s - p.time_s)))
    return sorted(found, key=lambda c: c.time_s)


def turn(approach: str, exit_leg: str) -> str:
    """The turn from approach to exit leg: "left", "through", "right" or "uturn".

    Legs go clockwise N, E, S, W. Coming from the north (driving south), the
    east leg is on the driver's left, the south leg straight on, the west leg
    on the right.
    """
    step = (LEGS.index(exit_leg) - LEGS.index(approach)) % 4
    return ("uturn", "left", "through", "right")[step]


def _label(points: list[TrackPoint]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for p in points:
        counts[p.label] += 1
    return max(sorted(counts), key=lambda label: counts[label])


def classify_track(points: list[TrackPoint], setup: VideoSetup) -> TrackMovement:
    """The movement of one track (its points in time order)."""
    track_id, label = points[0].track_id, _label(points)
    crossings = track_crossings(points, setup)
    entries = [c for c in crossings if c.inward]
    if entries:
        first = entries[0]
        exits = [c for c in crossings if not c.inward and c.time_s > first.time_s]
        if exits:
            last = exits[-1]
            return TrackMovement(track_id, label, COMPLETE, first.leg, last.leg,
                                 turn(first.leg, last.leg), first.time_s)  # fmt: skip
        return TrackMovement(track_id, label, ENTERED_ONLY, first.leg, "", "", first.time_s)
    exits = [c for c in crossings if not c.inward]
    if exits:
        return TrackMovement(track_id, label, EXITED_ONLY, "", exits[-1].leg, "", exits[-1].time_s)
    return TrackMovement(track_id, label, NO_CROSSING, "", "", "", points[0].time_s)


def track_movements(points: Iterable[TrackPoint], setup: VideoSetup) -> list[TrackMovement]:
    """Classify every track in a list of points (any order), sorted by track number."""
    tracks: dict[int, list[TrackPoint]] = defaultdict(list)
    for p in points:
        tracks[p.track_id].append(p)
    return [
        classify_track(sorted(tracks[k], key=lambda p: p.time_s), setup) for k in sorted(tracks)
    ]
