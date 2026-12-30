"""Milestone 4, step 1: train the shared PPO policy.

Run it from the repository root (needs the RL extra)::

    uv sync --extra rl
    uv run --extra rl python scripts/m4_train_rl.py --run 0
    uv run --extra rl python scripts/m4_train_rl.py --run 1
    uv run --extra rl python scripts/m4_train_rl.py --run 2

Each run trains for the fixed budget (``omniflow.rl.train.TRAINING_BUDGET``
agent-steps, about 40 minutes on 4 CPU cores) and writes its checkpoints,
episode log and settings to ``results/models/m4/run<N>/``. Training is not
bit-for-bit reproducible across machines (DESIGN.md 11.1): the committed
checkpoints are what the evaluation uses.

``--smoke`` trains for a tiny budget into ``results/raw/`` to check that
everything works (about 2 minutes).
"""

from __future__ import annotations

import argparse
import sys
import time

from omniflow.config import SIM_END_S
from omniflow.paths import DELAND_NET, DEMAND_DIR, REPO_ROOT, RESULTS_DIR
from omniflow.rl.env import EnvConfig
from omniflow.rl.train import TRAINING_BUDGET, run_seeds, train


def main() -> int:
    """Train one run; return a process exit code."""
    parser = argparse.ArgumentParser(description="Train the M4 shared PPO policy.")
    parser.add_argument("--run", type=int, default=0, help="Training run number (0, 1, 2).")
    parser.add_argument("--simulations", type=int, default=4, help="Simulations in parallel.")
    parser.add_argument("--smoke", action="store_true", help="Tiny budget, output in results/raw.")
    args = parser.parse_args()

    budget = 40_000 if args.smoke else TRAINING_BUDGET
    base = RESULTS_DIR / "raw" / "m4_smoke" if args.smoke else RESULTS_DIR / "models" / "m4"
    out_dir = base / f"run{args.run}"
    config = EnvConfig(
        net_file=DELAND_NET,
        routes_file=DEMAND_DIR / "peak.rou.xml",
        end_s=SIM_END_S,
        base_seed=run_seeds(args.run),
    )
    print(f"OmniFlow M4: training run {args.run}, budget {budget:,} agent-steps")
    print(f"  Training seeds from {config.base_seed}, demand scale "
          f"{config.scale_low}-{config.scale_high}, {args.simulations} simulations")  # fmt: skip
    started = time.perf_counter()
    result = train(
        config=config, run=args.run, out_dir=out_dir, budget=budget,
        n_simulations=args.simulations,
    )  # fmt: skip
    minutes = (time.perf_counter() - started) / 60
    print(f"  Finished in {minutes:.0f} min. Checkpoints:")
    for steps, path in result.checkpoints:
        print(f"    {steps:>9,}  {path.relative_to(REPO_ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
