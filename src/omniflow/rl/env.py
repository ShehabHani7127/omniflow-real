"""The training environment: several SUMO simulations, one slot per agent.

Stable-Baselines3's PPO trains one policy on a *vectorised* environment: a
list of environments stepped together. Here every **agent** (signal) of every
simulation is one slot of that list. All slots feed the same policy, which is
exactly parameter sharing: with 4 simulations of 19 signals, each PPO step
collects 76 experiences.

Each simulation runs in its own worker process (``libsumo`` holds one
simulation per process). When a simulation reaches the end of the scenario,
the worker starts the next training episode by itself and reports the end
as a *time limit* (truncation), so PPO keeps valuing the state after it.

Training episodes use training seeds only (1000 and up, DESIGN.md 9.1) and a
random demand scale per episode (SUMO's ``--scale``), so the policy sees both
lighter and full traffic. Evaluation always uses the unscaled demand.
"""

from __future__ import annotations

import multiprocessing
import time
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
from stable_baselines3.common.vec_env import VecEnv
from stable_baselines3.common.vec_env.base_vec_env import VecEnvIndices

from omniflow.config import TRAINING_SEED_START
from omniflow.control.baselines import build_signal_agents
from omniflow.rl.core import DECISION_INTERVAL_S, OBS_SIZE, REWARD_SCALE
from omniflow.sumo_tools import get_connection, sumo_binary


@dataclass(frozen=True)
class EnvConfig:
    """Everything a worker needs to run training episodes (picklable).

    Attributes:
        net_file: SUMO network.
        routes_file: Traffic demand.
        end_s: Episode length in simulated seconds.
        scale_low: Smallest demand scale drawn for an episode.
        scale_high: Largest demand scale drawn for an episode.
        base_seed: First training seed.
    """

    net_file: Path
    routes_file: Path
    end_s: int
    scale_low: float = 0.6
    scale_high: float = 1.0
    base_seed: int = TRAINING_SEED_START


def episode_seed_and_scale(
    config: EnvConfig, worker: int, n_workers: int, episode: int
) -> tuple[int, float]:
    """The seed and demand scale of one worker's ``episode``-th episode (reproducible)."""
    seed = config.base_seed + episode * n_workers + worker
    scale = float(np.random.default_rng(seed).uniform(config.scale_low, config.scale_high))
    return seed, round(scale, 3)


class _Simulation:
    """One SUMO simulation with its agents, inside a worker process."""

    def __init__(self, config: EnvConfig, worker: int, n_workers: int) -> None:
        self.config, self.worker, self.n_workers = config, worker, n_workers
        self.agents = build_signal_agents(config.net_file)
        self.conn = get_connection("libsumo")
        self.episode = -1
        self.time_s = 0
        self.returns = np.zeros(self.agents.n_agents)
        self.steps = 0
        self.arrived = 0
        self.started_at = 0.0
        self.seed, self.scale = 0, 1.0

    def reset(self) -> np.ndarray:
        if self.episode >= 0:
            self.conn.close()
        self.episode += 1
        self.seed, self.scale = episode_seed_and_scale(
            self.config, self.worker, self.n_workers, self.episode
        )
        self.conn.start(
            [
                str(sumo_binary("sumo")),
                f"--net-file={self.config.net_file}",
                f"--route-files={self.config.routes_file}",
                f"--seed={self.seed}",
                f"--scale={self.scale}",
                f"--end={self.config.end_s}",
                "--no-step-log=true",
                "--no-warnings=true",
            ]
        )
        self.agents.start(self.conn)
        self.time_s, self.steps, self.arrived = 0, 0, 0
        self.returns[:] = 0.0
        self.started_at = time.perf_counter()
        return self.agents.observe(self.conn, self.time_s)

    def step(self, actions: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool, dict[str, Any]]:
        self.agents.apply(self.conn, self.time_s, actions)
        halted = np.zeros(self.agents.n_agents)
        for _ in range(DECISION_INTERVAL_S):
            self.agents.tick(self.conn, self.time_s)
            self.conn.simulationStep()
            self.time_s += 1
            halted += self.agents.halted(self.conn)
            self.arrived += self.conn.simulation.getArrivedNumber()
        rewards = -halted / REWARD_SCALE
        self.returns += rewards
        self.steps += 1
        observation = self.agents.observe(self.conn, self.time_s)
        done = self.time_s >= self.config.end_s
        info: dict[str, Any] = {}
        if done:
            info = {
                "returns": self.returns.copy(),
                "length": self.steps,
                "seed": self.seed,
                "scale": self.scale,
                "arrived": self.arrived,
                "seconds": time.perf_counter() - self.started_at,
            }
        return observation, rewards, done, info

    def close(self) -> None:
        if self.episode >= 0:
            self.conn.close()


def _worker(remote: Connection, config: EnvConfig, worker: int, n_workers: int) -> None:
    """Serve one simulation: answer "reset", "step" and "close" messages."""
    simulation = _Simulation(config, worker, n_workers)
    try:
        while True:
            command, data = remote.recv()
            if command == "reset":
                remote.send(simulation.reset())
            elif command == "step":
                observation, rewards, done, info = simulation.step(data)
                if done:
                    info["terminal_observation"] = observation
                    observation = simulation.reset()
                remote.send((observation, rewards, done, info))
            elif command == "close":
                break
    finally:
        simulation.close()
        remote.close()


class SignalVecEnv(VecEnv):
    """Stable-Baselines3 vectorised environment: one slot per agent per simulation."""

    def __init__(self, config: EnvConfig, n_simulations: int) -> None:
        """Start ``n_simulations`` worker processes."""
        self.n_agents = build_signal_agents(config.net_file).n_agents
        self.n_simulations = n_simulations
        context = multiprocessing.get_context("spawn")
        self.remotes, self.processes = [], []
        for worker in range(n_simulations):
            local, remote = context.Pipe()
            process = context.Process(
                target=_worker, args=(remote, config, worker, n_simulations), daemon=True
            )
            process.start()
            remote.close()
            self.remotes.append(local)
            self.processes.append(process)
        self.episode_log: list[dict[str, Any]] = []
        observation_space = gym.spaces.Box(0.0, 1.0, shape=(OBS_SIZE,), dtype=np.float32)
        super().__init__(n_simulations * self.n_agents, observation_space, gym.spaces.Discrete(2))

    def reset(self) -> np.ndarray:
        """Start an episode in every simulation."""
        for remote in self.remotes:
            remote.send(("reset", None))
        return np.concatenate([remote.recv() for remote in self.remotes])

    def step_async(self, actions: np.ndarray) -> None:
        """Send each simulation its agents' actions."""
        for k, remote in enumerate(self.remotes):
            remote.send(("step", actions[k * self.n_agents : (k + 1) * self.n_agents]))

    def step_wait(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]]]:
        """Collect observations, rewards and episode ends from every simulation."""
        observations, rewards, dones, infos = [], [], [], []
        for remote in self.remotes:
            observation, reward, done, info = remote.recv()
            observations.append(observation)
            rewards.append(reward)
            dones.append(np.full(self.n_agents, done))
            for agent in range(self.n_agents):
                agent_info: dict[str, Any] = {}
                if done:
                    agent_info = {
                        "terminal_observation": info["terminal_observation"][agent],
                        "TimeLimit.truncated": True,
                        "episode": {"r": float(info["returns"][agent]), "l": info["length"],
                                    "t": info["seconds"]},
                    }  # fmt: skip
                infos.append(agent_info)
            if done:
                self.episode_log.append(
                    {key: info[key] for key in ("seed", "scale", "arrived", "seconds", "length")}
                    | {"mean_return": float(np.mean(info["returns"]))}
                )
        return (
            np.concatenate(observations),
            np.concatenate(rewards).astype(np.float32),
            np.concatenate(dones),
            infos,
        )

    def close(self) -> None:
        """Stop the worker processes."""
        for remote in self.remotes:
            remote.send(("close", None))
        for process in self.processes:
            process.join(timeout=30)

    def get_attr(self, attr_name: str, indices: VecEnvIndices = None) -> list[object]:
        """Only ``render_mode`` is asked for (it is None: no rendering)."""
        return [None for _ in self._get_indices(indices)]

    def set_attr(self, attr_name: str, value: object, indices: VecEnvIndices = None) -> None:
        """Not supported."""
        raise NotImplementedError

    def env_method(
        self, method_name: str, *args: object, indices: VecEnvIndices = None, **kwargs: object
    ) -> list[object]:
        """Not supported."""
        raise NotImplementedError

    def env_is_wrapped(
        self, wrapper_class: type[gym.Wrapper], indices: VecEnvIndices = None
    ) -> list[bool]:
        """No slot is wrapped."""
        return [False for _ in self._get_indices(indices)]
