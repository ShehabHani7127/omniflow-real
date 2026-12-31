"""Run a trained policy as a controller in the shared runner (``omniflow.runner``).

The policy controller uses the very same ``SignalAgents`` code as training:
the same observations, the same keep/switch rules, the same yellow and
all-red. Only who chooses the actions differs: here the trained network,
deterministically (no random exploration).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import numpy as np

from omniflow.control.baselines import build_signal_agents
from omniflow.rl.core import DECISION_INTERVAL_S, SignalAgents

#: Maps the observations of all agents to their actions.
Policy = Callable[[np.ndarray], np.ndarray]


@dataclass
class PolicyController:
    """Every DECISION_INTERVAL_S seconds, ask the policy for every agent's action."""

    agents: SignalAgents
    policy: Policy
    name: str = "rl"

    def additional_files(self) -> list[Path]:
        """No extra files: decisions are made in Python."""
        return []

    def start(self, conn: ModuleType) -> None:
        """Give every signal its first phase."""
        self.agents.start(conn)

    def step(self, conn: ModuleType, time_s: float) -> None:
        """Decide on the decision seconds, then advance changes and the maximum green."""
        if int(time_s) % DECISION_INTERVAL_S == 0:
            observation = self.agents.observe(conn, time_s)
            self.agents.apply(conn, time_s, self.policy(observation))
        self.agents.tick(conn, time_s)


def load_ppo_policy(model_file: Path) -> Policy:
    """Load a Stable-Baselines3 PPO model as a deterministic policy (CPU, one thread)."""
    import torch
    from stable_baselines3 import PPO

    torch.set_num_threads(1)
    model = PPO.load(str(model_file), device="cpu")

    def policy(observation: np.ndarray) -> np.ndarray:
        actions, _ = model.predict(observation, deterministic=True)
        return np.asarray(actions)

    return policy


def make_policy_controller(net_file: Path, model_file: Path, name: str = "rl") -> PolicyController:
    """Build the controller for a saved model (picklable through ``functools.partial``)."""
    return PolicyController(build_signal_agents(net_file), load_ppo_policy(model_file), name)
