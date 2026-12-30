"""Tests for confidence intervals over seeds."""

from __future__ import annotations

import pytest

from omniflow.metrics.stats import mean_ci, paired_difference_ci


def test_mean_ci_known_values():
    ci = mean_ci([1, 2, 3, 4, 5])
    # sd = 1.5811, t(0.975, 4) = 2.7764, half width = 2.7764 x 1.5811 / sqrt(5) = 1.9632
    assert ci.mean == pytest.approx(3)
    assert ci.half_width == pytest.approx(1.9632, abs=1e-3)
    assert ci.n == 5


def test_paired_differences_remove_shared_day_to_day_variation():
    busy_days = [100, 300, 200, 400, 250]
    a = [x + 10 for x in busy_days]  # always exactly 10 worse
    ci = paired_difference_ci(a, busy_days)
    assert ci.mean == pytest.approx(10)
    assert ci.half_width == pytest.approx(0)
    assert ci.excludes_zero


def test_errors():
    with pytest.raises(ValueError):
        mean_ci([1.0])
    with pytest.raises(ValueError):
        paired_difference_ci([1, 2], [1, 2, 3])


def test_mean_is_the_same_on_every_python_version():
    """Plain sum() gives 0.9999999999999999 for ten 0.1s on Python 3.11 but 1.0 on 3.12+.

    mean_ci must not depend on that, or a mean on a rounding tie (such as
    2031.255) rounds differently on different Pythons and CI's byte-for-byte
    checks fail. math.fsum adds exactly and gives 1.0 everywhere.
    """
    assert mean_ci([0.1] * 10).mean == 0.1
    assert mean_ci([0.1] * 10 + [0.3] * 10).mean == 0.2
