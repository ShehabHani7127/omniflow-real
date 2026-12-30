"""Compare simulated traffic with counted traffic: the GEH statistic.

For one counting location, with M the simulated and C the counted volume in
vehicles per hour, GEH is the square root of 2 (M - C)^2 / (M + C).

GEH tolerates small absolute differences on small volumes and demands more on
big ones. The usual target is GEH below 5 at 85% of the locations
(DESIGN.md section 5.3).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: GEH below this value counts as a good match.
GEH_GOOD = 5.0
#: Share of locations that should be below ``GEH_GOOD``.
GEH_TARGET_SHARE = 0.85


def geh(simulated: float, counted: float) -> float:
    """Return the GEH statistic for hourly volumes ``simulated`` and ``counted``.

    Raises:
        ValueError: If a volume is negative.
    """
    if simulated < 0 or counted < 0:
        raise ValueError("Volumes cannot be negative")
    if simulated + counted == 0:
        return 0.0
    return math.sqrt(2 * (simulated - counted) ** 2 / (simulated + counted))


@dataclass(frozen=True)
class CalibrationRow:
    """One counting location in the calibration table.

    Attributes:
        location_id: ``"fdot-<cosite>"`` or ``"tmc-<signal>-<approach>-<movement>"``.
        kind: ``"road (both directions)"`` or ``"turning movement"``.
        description: Where it is, in words.
        source: Where the count comes from.
        target_veh_h: Counted (or AADT-derived) vehicles per hour.
        simulated_veh_h: Mean simulated vehicles per hour over the seeds.
        simulated_per_seed: Simulated vehicles per hour for every seed.
        geh: GEH of the mean simulated volume against the target.
        holdout: True if the location was kept out of calibration.
    """

    location_id: str
    kind: str
    description: str
    source: str
    target_veh_h: float
    simulated_veh_h: float
    simulated_per_seed: tuple[int, ...]
    geh: float
    holdout: bool


@dataclass(frozen=True)
class GehSummary:
    """How well a group of locations matches."""

    locations: int
    below_target: int
    median_geh: float

    @property
    def share_below_target(self) -> float:
        """Share of locations with GEH below 5 (0 if there are none)."""
        return self.below_target / self.locations if self.locations else 0.0

    @property
    def meets_target(self) -> bool:
        """True if at least 85% of the locations have GEH below 5."""
        return self.locations > 0 and self.share_below_target >= GEH_TARGET_SHARE


def summarize(rows: list[CalibrationRow]) -> GehSummary:
    """Summarize the GEH values of ``rows``."""
    values = sorted(r.geh for r in rows)
    if not values:
        return GehSummary(0, 0, 0.0)
    middle = len(values) // 2
    median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
    return GehSummary(
        locations=len(values),
        below_target=sum(v < GEH_GOOD for v in values),
        median_geh=median,
    )
