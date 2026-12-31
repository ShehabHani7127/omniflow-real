"""Tests for the turning-movement template and the rules for reading it."""

from __future__ import annotations

import csv

import pytest
import sumolib

from omniflow.demand.counts import COLUMNS, read_turning_counts, write_turning_template
from omniflow.network.inventory import read_signal_inventory

pytestmark = pytest.mark.sumo


@pytest.fixture(scope="module")
def tiny(tiny_net_file):
    net = sumolib.net.readNet(str(tiny_net_file), withPrograms=True)
    return net, read_signal_inventory(tiny_net_file)


def write_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(dict.fromkeys(COLUMNS, "") | row)


def counted(begin, end, vehicles, **extra):
    row = {"count_id": "x", "signal_no": "1", "approach": "E", "movement": "left",
           "begin": begin, "end": end, "vehicles": str(vehicles), "source": "video",
           "is_placeholder": "false", "holdout": "false"}  # fmt: skip
    return row | extra


def test_template_lists_every_movement_with_empty_counts(tiny, tmp_path):
    net, signals = tiny
    path = tmp_path / "turning.csv"
    assert write_turning_template(path, net, signals, suggested=(1,))
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 10  # 3 approaches x 3 movements + the north through movement
    assert all(r["vehicles"] == "" and r["is_placeholder"] == "true" for r in rows)
    assert not write_turning_template(path, net, signals, suggested=(1,))  # never overwritten


def test_empty_template_rows_are_pending_not_counted(tiny, tmp_path):
    net, signals = tiny
    path = tmp_path / "turning.csv"
    write_turning_template(path, net, signals, suggested=(1,))
    counts, pending = read_turning_counts(path, net, signals)
    assert counts == []
    assert len(pending) == 10


def test_quarter_hours_add_up_to_an_hourly_volume(tiny, tmp_path):
    net, signals = tiny
    path = tmp_path / "turning.csv"
    write_rows(path, [counted("16:30", "16:45", 10), counted("16:45", "17:00", 12),
                      counted("17:00", "17:15", 9), counted("17:15", "17:30", 11)])  # fmt: skip
    [count], pending = read_turning_counts(path, net, signals)
    assert count.vehicles_per_hour == 42
    assert (count.approach, count.movement) == ("E", "left")
    assert count.location_id == "tmc-01-E-left"
    assert pending == []


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([counted("16:30", "17:30", 5, is_placeholder="true")], "must not contain a number"),
        ([counted("16:30", "17:30", "", is_placeholder="false")], "must be true"),
        ([counted("16:30", "17:00", 5)], "cover"),
        ([counted("16:30", "17:30", 5, approach="N", movement="left")], "no left movement"),
        ([counted("16:30", "17:30", 5, signal_no="9")], "no signal number 9"),
        ([counted("16:00", "17:30", 5)], "outside the modelled hour"),
        ([counted("16:30", "17:30", "5.5")], "whole number"),
    ],
)
def test_rule_violations_are_rejected_with_a_reason(tiny, tmp_path, rows, message):
    net, signals = tiny
    path = tmp_path / "turning.csv"
    write_rows(path, rows)
    with pytest.raises(ValueError, match=message):
        read_turning_counts(path, net, signals)


def test_missing_file_means_no_counts(tiny, tmp_path):
    net, signals = tiny
    assert read_turning_counts(tmp_path / "none.csv", net, signals) == ([], [])
