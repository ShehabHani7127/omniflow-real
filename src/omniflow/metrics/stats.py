"""Confidence intervals over seeds (DESIGN.md section 9.3).

For one controller and one metric there is one value per seed. The 95%
confidence interval of the mean is mean +/- t * s / sqrt(n), with s the
sample standard deviation and t from Student's t-distribution with n - 1
degrees of freedom.

Two controllers are compared with **paired** differences: both ran on the
same seeds, so for each seed we take "A minus B" and build the interval of
the mean difference. That removes the day-to-day variation both share.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from scipy import stats


@dataclass(frozen=True)
class MeanCI:
    """A mean with its 95% confidence interval.

    Attributes:
        mean: The average over seeds.
        low: Lower end of the 95% interval.
        high: Upper end of the 95% interval.
        n: Number of seeds.
    """

    mean: float
    low: float
    high: float
    n: int

    @property
    def half_width(self) -> float:
        """Half the width of the interval (the "+/-" part)."""
        return (self.high - self.low) / 2

    @property
    def excludes_zero(self) -> bool:
        """True if the whole interval is above or below zero."""
        return self.low > 0 or self.high < 0


def mean_ci(values: list[float], confidence: float = 0.95) -> MeanCI:
    """Mean and confidence interval of ``values``.

    Raises:
        ValueError: With fewer than two values (no spread can be estimated).
    """
    n = len(values)
    if n < 2:
        raise ValueError("A confidence interval needs at least two values")
    # math.fsum adds exactly (then rounds once), so the result is the same on every
    # Python version. Plain sum() changed in Python 3.12 (compensated summation),
    # and a mean that sits on a rounding tie, such as 2031.255, then rounded
    # differently on 3.11 and 3.12.
    mean = math.fsum(values) / n
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1))
    half = stats.t.ppf((1 + confidence) / 2, n - 1) * sd / math.sqrt(n)
    return MeanCI(mean=mean, low=mean - half, high=mean + half, n=n)


def paired_difference_ci(a: list[float], b: list[float], confidence: float = 0.95) -> MeanCI:
    """Confidence interval of the mean of ``a[i] - b[i]`` over paired seeds.

    Raises:
        ValueError: If the lists have different lengths.
    """
    if len(a) != len(b):
        raise ValueError("Paired values need the same number of seeds")
    return mean_ci([x - y for x, y in zip(a, b, strict=True)], confidence)
