"""Milestone 5: measure how many vehicles SUMO's --scale really keeps on the peak demand.

Run it from the repository root::

    uv run python scripts/m5_sumo_scale_check.py

SUMO's ``--scale`` should keep a share of the vehicles equal to the factor,
but it always keeps the first vehicle of every flow, and the peak demand has
5,360 flows of about two vehicles each over the 90 simulated minutes. This
script loads the peak demand at factors 1.0, 0.6 and 0.3 for validation seed
100 and training seed 1000 and counts the vehicles SUMO loaded (signals do
not matter for that count: vehicles stuck for 1 s are teleported to keep the
runs short). Writes ``results/m5_stress/sumo_scale_check.csv``. M4 trained
with factors 0.6 to 1.0, so this is the share of traffic it really saw.
"""

from __future__ import annotations

import csv
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from omniflow.config import SIM_END_S
from omniflow.paths import DELAND_NET, DEMAND_DIR, M5_RESULTS_DIR, REPO_ROOT
from omniflow.sumo_tools import sumo_binary

FACTORS = (1.0, 0.6, 0.3)
SEEDS = (100, 1000)


def loaded_vehicles(scale: float, seed: int, work: Path) -> int:
    """Number of vehicles SUMO loads from the peak demand with ``--scale``."""
    out = work / f"statistics_{scale}_{seed}.xml"
    subprocess.run(
        [str(sumo_binary("sumo")), "-n", str(DELAND_NET), "-r", str(DEMAND_DIR / "peak.rou.xml"),
         "--scale", str(scale), "--seed", str(seed), "--end", str(SIM_END_S), "--no-step-log",
         "--no-warnings", "--time-to-teleport", "1", "--statistic-output", str(out)],
        check=True, capture_output=True,
    )  # fmt: skip
    return int(re.search(r'loaded="(\d+)"', out.read_text(encoding="utf-8")).group(1))


def main() -> int:
    """Measure and write the table; return a process exit code."""
    print("OmniFlow M5: how many vehicles does SUMO's --scale keep?")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in SEEDS:
            full = loaded_vehicles(1.0, seed, Path(tmp))
            for scale in FACTORS:
                n = full if scale == 1.0 else loaded_vehicles(scale, seed, Path(tmp))
                rows.append({"seed": seed, "scale": scale, "loaded": n,
                             "share_kept": round(n / full, 4)})  # fmt: skip
                print(f"  seed {seed}, --scale {scale}: {n} vehicles, {n / full:.1%} of all")
    M5_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = M5_RESULTS_DIR / "sumo_scale_check.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, ["seed", "scale", "loaded", "share_kept"],
                                lineterminator="\n")  # fmt: skip
        writer.writeheader()
        writer.writerows(rows)
    print(f"  Written       : {out.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
