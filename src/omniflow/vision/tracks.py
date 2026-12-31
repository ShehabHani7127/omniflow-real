"""The tracks file: every tracked vehicle's position over time (M6).

Detection (YOLO + ByteTrack) is slow: about real time on a laptop CPU. Its
output is therefore saved once, as a CSV of positions plus a small JSON file
describing how it was made, and everything after it (counting, accuracy)
reads that file and runs in seconds.

The tracks file holds positions in pixels only, no images, so it shows no
faces or licence plates. It is still kept out of git because it is large
(``results/raw/``).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from pathlib import Path

from omniflow.vision.movements import TrackPoint

TRACK_FIELDS = ["time_s", "track_id", "label", "x", "y"]


def write_tracks(points: Iterable[TrackPoint], csv_file: Path) -> int:
    """Write track points to a CSV file; returns how many were written."""
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(TRACK_FIELDS)
        for p in points:
            writer.writerow([f"{p.time_s:.3f}", p.track_id, p.label, f"{p.x:.1f}", f"{p.y:.1f}"])
            count += 1
    return count


def read_tracks(csv_file: Path) -> list[TrackPoint]:
    """Read a tracks file written by ``write_tracks``."""
    with csv_file.open(newline="", encoding="utf-8") as handle:
        return [
            TrackPoint(int(r["track_id"]), float(r["time_s"]), float(r["x"]), float(r["y"]),
                       r["label"])
            for r in csv.DictReader(handle)
        ]  # fmt: skip


def write_track_info(info: dict, json_file: Path) -> None:
    """Write how a tracks file was made (video, frame rate, model, settings)."""
    json_file.parent.mkdir(parents=True, exist_ok=True)
    json_file.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8", newline="\n")


def read_track_info(json_file: Path) -> dict:
    """Read ``write_track_info``'s file."""
    return json.loads(json_file.read_text(encoding="utf-8"))
