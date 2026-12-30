"""Train the shared PPO policy (DESIGN.md section 7.5).

Everything that decides the result is fixed here, before training, and
written into the report: the budget, the hyperparameters (one setting, not
tuned), the training seeds and the demand range. Several independent
training runs differ only in ``run``: the PPO seed and the training seeds.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback

from omniflow.config import TRAINING_SEED_START
from omniflow.rl.env import EnvConfig, SignalVecEnv

#: Agent-steps (one decision of one signal) per training run, fixed in advance.
TRAINING_BUDGET = 1_000_000
#: Checkpoints are saved at these shares of the budget; the validation seeds
#: choose among them (DESIGN.md 9.1).
CHECKPOINT_SHARES = (0.25, 0.5, 0.75, 1.0)
#: Training seeds of run r start here (all at or above 1000, never test or
#: validation seeds).
SEEDS_PER_RUN = 10_000


@dataclass(frozen=True)
class PPOSettings:
    """The PPO hyperparameters: Stable-Baselines3 defaults, except where noted.

    One setting, chosen before training and not tuned.
    """

    n_steps: int = 256  # per agent slot: 256 decisions = 1,280 simulated seconds
    batch_size: int = 1024
    n_epochs: int = 10
    learning_rate: float = 3e-4
    gamma: float = 0.99  # a decision every 5 s: looks about 500 s ahead
    gae_lambda: float = 0.95
    clip_range: float = 0.2
    ent_coef: float = 0.01  # a little exploration bonus (SB3 default: 0)
    vf_coef: float = 0.5
    max_grad_norm: float = 0.5
    net_arch: tuple[int, ...] = field(default=(64, 64))  # small two-layer network


def run_seeds(run: int) -> int:
    """First training seed of training run ``run``."""
    return TRAINING_SEED_START + run * SEEDS_PER_RUN


class CheckpointAndLog(BaseCallback):
    """Save checkpoints at fixed shares of the budget; log every finished episode."""

    def __init__(self, budget: int, out_dir: Path, env: SignalVecEnv) -> None:
        """Save into ``out_dir``; read finished episodes from ``env``."""
        super().__init__()
        self.thresholds = [round(budget * share) for share in CHECKPOINT_SHARES]
        self.out_dir = out_dir
        self.env_ref = env
        self.saved: list[tuple[int, Path]] = []
        self.logged = 0

    def _on_step(self) -> bool:
        while self.thresholds and self.num_timesteps >= self.thresholds[0]:
            target = self.thresholds.pop(0)
            path = self.out_dir / f"checkpoint_{target}.zip"
            self.model.save(path)
            self.saved.append((target, path))
        log = self.env_ref.episode_log
        for entry in log[self.logged :]:
            entry["agent_steps"] = self.num_timesteps
        self.logged = len(log)
        return True


@dataclass(frozen=True)
class TrainingResult:
    """Where a training run's outputs went."""

    checkpoints: list[tuple[int, Path]]
    episodes_csv: Path
    settings_json: Path


def train(
    *,
    config: EnvConfig,
    run: int,
    out_dir: Path,
    budget: int = TRAINING_BUDGET,
    n_simulations: int = 4,
    settings: PPOSettings | None = None,
) -> TrainingResult:
    """Train one run and save its checkpoints, episode log and settings."""
    import torch

    torch.set_num_threads(2)
    settings = settings or PPOSettings()
    out_dir.mkdir(parents=True, exist_ok=True)
    env = SignalVecEnv(config, n_simulations)
    try:
        model = PPO(
            "MlpPolicy",
            env,
            n_steps=settings.n_steps,
            batch_size=settings.batch_size,
            n_epochs=settings.n_epochs,
            learning_rate=settings.learning_rate,
            gamma=settings.gamma,
            gae_lambda=settings.gae_lambda,
            clip_range=settings.clip_range,
            ent_coef=settings.ent_coef,
            vf_coef=settings.vf_coef,
            max_grad_norm=settings.max_grad_norm,
            policy_kwargs={"net_arch": list(settings.net_arch)},
            seed=run,
            device="cpu",
            verbose=0,
        )
        callback = CheckpointAndLog(budget, out_dir, env)
        model.learn(total_timesteps=budget, callback=callback)
        if callback.thresholds:  # the last rollout can end just short of the budget
            path = out_dir / f"checkpoint_{budget}.zip"
            model.save(path)
            callback.saved.append((budget, path))
    finally:
        env.close()

    episodes_csv = out_dir / "episodes.csv"
    columns = ["agent_steps", "seed", "scale", "length", "arrived", "mean_return", "seconds"]
    with episodes_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for entry in env.episode_log:
            writer.writerow({key: entry.get(key, "") for key in columns})
    settings_json = out_dir / "settings.json"
    record = {
        "run": run,
        "budget_agent_steps": budget,
        "simulations_in_parallel": n_simulations,
        "first_training_seed": config.base_seed,
        "demand_scale_range": [config.scale_low, config.scale_high],
        "episode_seconds": config.end_s,
        "ppo": asdict(settings),
        "hyperparameter_settings_tried": 1,
    }
    settings_json.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return TrainingResult(callback.saved, episodes_csv, settings_json)
