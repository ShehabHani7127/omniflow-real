"""Tests for the GEH statistic and its summary."""

from __future__ import annotations

import math

import pytest

from omniflow.demand.calibration import CalibrationRow, geh, summarize


@pytest.mark.parametrize(
    ("simulated", "counted", "expected"),
    [
        (15, 10, math.sqrt(2)),  # the "50% error" that hardly matters
        (2400, 2000, 8.528),  # the "only 20%" that matters a lot
        (100, 100, 0.0),
        (0, 0, 0.0),
    ],
)
def test_geh_known_values(simulated, counted, expected):
    assert geh(simulated, counted) == pytest.approx(expected, abs=1e-3)


def test_geh_is_symmetric():
    assert geh(300, 200) == geh(200, 300)


def test_geh_rejects_negative_volumes():
    with pytest.raises(ValueError):
        geh(-1, 10)


def row(value: float, holdout: bool = False) -> CalibrationRow:
    return CalibrationRow("x", "road", "", "", 100.0, 100.0, (100,), value, holdout)


def test_summary_counts_locations_below_five_and_the_median():
    summary = summarize([row(1.0), row(4.9), row(5.0), row(12.0)])
    assert (summary.locations, summary.below_target) == (4, 2)
    assert summary.median_geh == pytest.approx((4.9 + 5.0) / 2)
    assert summary.share_below_target == 0.5
    assert not summary.meets_target


def test_summary_target_needs_85_percent():
    assert summarize([row(1.0)] * 17 + [row(9.0)] * 3).meets_target  # exactly 85%
    assert not summarize([]).meets_target
