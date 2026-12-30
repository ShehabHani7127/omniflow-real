"""Turning-movement counts: the template, and reading what was counted.

``data/counts/turning_movements.csv`` is where hand counts and, later, the
video counts (milestone M6) go. Each row is one movement at one signal
("from the north, turning left at signal #14") in one time interval.

Rules, enforced when the file is read:

* A row with an **empty** ``vehicles`` cell is a movement that still has to be
  counted. It must say ``is_placeholder=true`` and is skipped by calibration.
* A row **with** a number is a real count and must say ``is_placeholder=false``.
  The project never puts invented numbers in data files.
* The intervals of one movement must cover the whole modelled hour
  (16:30-17:30) exactly; they are added up to an hourly volume.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import sumolib

from omniflow.config import MODELLED_HOUR
from omniflow.demand.locations import APPROACHES, signal_movements
from omniflow.network.inventory import SignalRecord

COLUMNS = (
    "count_id",
    "signal_no",
    "intersection",
    "approach",
    "movement",
    "begin",
    "end",
    "vehicles",
    "count_date",
    "source",
    "is_placeholder",
    "holdout",
    "notes",
)

#: Signals suggested for the first video counts (inventory numbers): Woodland
#: & New York (the main crossing), New York & Amelia, Woodland & Voorhis (where
#: FDOT's value looks unusual) and Woodland & Plymouth (the north gateway).
SUGGESTED_SIGNALS = (14, 12, 18, 2)


def _minutes(clock: str) -> int:
    hours, minutes = clock.strip().split(":")
    return int(hours) * 60 + int(minutes)


def write_turning_template(
    csv_file: Path,
    net: sumolib.net.Net,
    signals: list[SignalRecord],
    suggested: tuple[int, ...] = SUGGESTED_SIGNALS,
) -> bool:
    """Write the template with one row per movement still to be counted.

    The file is written only if it does not exist yet, so counts that were
    already entered are never overwritten.

    Args:
        csv_file: Where to write the template.
        net: The network (with signal programs).
        signals: The signal inventory.
        suggested: Inventory numbers of the signals to list.

    Returns:
        True if the file was written, False if it already existed.
    """
    if csv_file.exists():
        return False
    by_number = {s.signal_no: s for s in signals}
    rows = []
    for number in suggested:
        signal = by_number[number]
        movements = sorted(
            signal_movements(net, signal.tls_id),
            key=lambda m: (APPROACHES.index(m.approach), m.movement),
        )
        for m in movements:
            rows.append(
                {
                    "count_id": f"tmc-{number:02d}-{m.approach}-{m.movement}",
                    "signal_no": number,
                    "intersection": signal.name,
                    "approach": m.approach,
                    "movement": m.movement,
                    "begin": MODELLED_HOUR[0],
                    "end": MODELLED_HOUR[1],
                    "vehicles": "",
                    "count_date": "",
                    "source": "to be counted",
                    "is_placeholder": "true",
                    "holdout": "false",
                    "notes": "",
                }
            )
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return True


@dataclass(frozen=True)
class TurnCount:
    """A counted turning movement, added up over the modelled hour.

    Attributes:
        location_id: ``"tmc-<signal>-<approach>-<movement>"``.
        signal_no: Signal number from the M1 inventory.
        intersection: The signal's name.
        approach: Where vehicles come from ("N", "E", "S" or "W").
        movement: "through", "left", "right" or "uturn".
        from_edge: Network edge leading into the signal.
        to_edge: Network edge the movement leads onto.
        vehicles_per_hour: Counted vehicles in the modelled hour.
        holdout: Kept out of calibration and used only to check it.
        sources: Where the counts came from (for example "video").
    """

    location_id: str
    signal_no: int
    intersection: str
    approach: str
    movement: str
    from_edge: str
    to_edge: str
    vehicles_per_hour: int
    holdout: bool
    sources: str


@dataclass(frozen=True)
class PendingCount:
    """A movement listed in the file but not counted yet."""

    location_id: str
    intersection: str
    approach: str
    movement: str


def _flag(value: str, column: str, row_no: int) -> bool:
    text = value.strip().lower()
    if text not in ("true", "false"):
        raise ValueError(f"row {row_no}: {column} must be true or false, got {value!r}")
    return text == "true"


def read_turning_counts(
    csv_file: Path, net: sumolib.net.Net, signals: list[SignalRecord]
) -> tuple[list[TurnCount], list[PendingCount]]:
    """Read and check the turning-movement file.

    Returns:
        The counted movements (hourly volumes) and the movements still to be
        counted.

    Raises:
        ValueError: If a row breaks one of the rules in the module docstring,
            with the row number and the reason.
    """
    if not csv_file.exists():
        return [], []
    by_number = {s.signal_no: s for s in signals}
    hour_begin, hour_end = (_minutes(t) for t in MODELLED_HOUR)

    counted: dict[str, dict[str, object]] = {}
    pending: dict[str, PendingCount] = {}
    with csv_file.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = set(COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{csv_file.name} is missing columns: {sorted(missing)}")
        for row_no, row in enumerate(reader, start=2):
            number = int(row["signal_no"])
            if number not in by_number:
                raise ValueError(f"row {row_no}: no signal number {number} in the inventory")
            signal = by_number[number]
            approach, movement = row["approach"].strip(), row["movement"].strip()
            match = [
                m
                for m in signal_movements(net, signal.tls_id)
                if m.approach == approach and m.movement == movement
            ]
            if not match:
                raise ValueError(
                    f"row {row_no}: signal #{number} has no {movement} movement from {approach}"
                )
            location_id = f"tmc-{number:02d}-{approach}-{movement}"
            placeholder = _flag(row["is_placeholder"], "is_placeholder", row_no)
            vehicles = row["vehicles"].strip()
            if not vehicles:
                if not placeholder:
                    raise ValueError(
                        f"row {row_no}: vehicles is empty, so is_placeholder must be true"
                    )
                pending[location_id] = PendingCount(location_id, signal.name, approach, movement)
                continue
            if placeholder:
                raise ValueError(
                    f"row {row_no}: a placeholder row must not contain a number; enter real "
                    "counts with is_placeholder=false"
                )
            if not vehicles.isdigit():
                raise ValueError(f"row {row_no}: vehicles must be a whole number, got {vehicles!r}")
            begin, end = _minutes(row["begin"]), _minutes(row["end"])
            if not (hour_begin <= begin < end <= hour_end):
                raise ValueError(
                    f"row {row_no}: interval {row['begin']}-{row['end']} is outside the "
                    f"modelled hour {MODELLED_HOUR[0]}-{MODELLED_HOUR[1]}"
                )
            entry = counted.setdefault(
                location_id,
                {"signal": signal, "match": match, "vehicles": 0, "minutes": [], "sources": set(),
                 "holdout": set()},
            )  # fmt: skip
            entry["vehicles"] += int(vehicles)
            entry["minutes"].append((begin, end))
            entry["sources"].add(row["source"].strip() or "unknown")
            entry["holdout"].add(_flag(row["holdout"], "holdout", row_no))

    counts = []
    for location_id, entry in sorted(counted.items()):
        intervals = sorted(entry["minutes"])
        covered = sum(e - b for b, e in intervals)
        overlapping = any(b < prev_e for (_, prev_e), (b, _) in pairwise(intervals))
        if overlapping or covered != hour_end - hour_begin:
            raise ValueError(
                f"{location_id}: intervals must cover {MODELLED_HOUR[0]}-{MODELLED_HOUR[1]} "
                f"exactly once (covered {covered} of {hour_end - hour_begin} minutes)"
            )
        if len(entry["holdout"]) > 1:
            raise ValueError(f"{location_id}: all rows of one movement need the same holdout")
        m = entry["match"][0]
        counts.append(
            TurnCount(
                location_id=location_id,
                signal_no=entry["signal"].signal_no,
                intersection=entry["signal"].name,
                approach=m.approach,
                movement=m.movement,
                from_edge=m.from_edge,
                to_edge=m.to_edge,
                vehicles_per_hour=entry["vehicles"],
                holdout=entry["holdout"].pop(),
                sources=", ".join(sorted(entry["sources"])),
            )
        )
        pending.pop(location_id, None)
    return counts, sorted(pending.values(), key=lambda p: p.location_id)
