"""Experiment constants, defined in exactly one place.

Every script and every controller reads these values from here, so the
scenario length and the seeds can never differ between controllers by
accident (DESIGN.md sections 8.1 and 9).
"""

from __future__ import annotations

#: The real-world hour the scenarios model (owner's decision D1): a normal
#: weekday afternoon peak while Stetson is in session.
MODELLED_HOUR = ("16:30", "17:30")

#: Seconds of simulated time before the analysis hour, so the empty network
#: can fill up. Not measured.
WARMUP_S = 900
#: The measured analysis hour, in seconds.
ANALYSIS_S = 3600
#: Seconds after the analysis hour, so vehicles that started in it can finish
#: under normal conditions.
COOLDOWN_S = 900
#: Start and end of the analysis hour in simulation time.
ANALYSIS_BEGIN_S = WARMUP_S
ANALYSIS_END_S = WARMUP_S + ANALYSIS_S
#: Total simulated time of one run.
SIM_END_S = WARMUP_S + ANALYSIS_S + COOLDOWN_S

#: Seeds for the final results tables (owner's decision D3). Used once.
TEST_SEEDS: tuple[int, ...] = tuple(range(10))
#: Seeds for tuning and checking (calibration check, baseline tuning, RL model
#: selection). Never used for the final tables.
VALIDATION_SEEDS: tuple[int, ...] = tuple(range(100, 105))
#: First seed for RL training episodes.
TRAINING_SEED_START = 1000
