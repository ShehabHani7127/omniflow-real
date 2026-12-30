"""Tests for the training environment and PPO training (need the RL extra).

Skipped when Stable-Baselines3 is not installed (``uv sync --extra rl``).
"""

from __future__ import annotations

import json

import numpy as np
import pytest

pytest.importorskip("stable_baselines3")

from omniflow.rl.controller import load_ppo_policy
from omniflow.rl.core import OBS_SIZE
from omniflow.rl.env import EnvConfig, SignalVecEnv, episode_seed_and_scale
from omniflow.rl.evaluation import Checkpoint, find_checkpoints, select_checkpoints
from omniflow.rl.train import PPOSettings, train

pytestmark = pytest.mark.sumo


def test_episode_seeds_and_scales_are_reproducible_and_never_reuse_a_seed():
    config = EnvConfig(net_file=None, routes_file=None, end_s=60, base_seed=1000)
    pairs = [episode_seed_and_scale(config, w, 2, e) for e in range(3) for w in range(2)]
    assert [seed for seed, _ in pairs] == [1000, 1001, 1002, 1003, 1004, 1005]
    assert pairs == [episode_seed_and_scale(config, w, 2, e) for e in range(3) for w in range(2)]
    assert all(0.6 <= scale <= 1.0 for _, scale in pairs)


def test_vec_env_steps_resets_and_reports_time_limits(toy_scenario):
    config = EnvConfig(toy_scenario.net_file, toy_scenario.route_file, end_s=30)
    env = SignalVecEnv(config, n_simulations=2)
    try:
        observation = env.reset()
        assert env.num_envs == 2  # 2 simulations x 1 signal
        assert observation.shape == (2, OBS_SIZE)
        for _ in range(6):  # 6 decisions x 5 s = the 30 s episode
            observation, rewards, dones, infos = env.step(np.array([1, 0]))
            assert rewards.shape == (2,) and (rewards <= 0).all()
        assert dones.all()
        assert all(info["TimeLimit.truncated"] for info in infos)
        assert infos[0]["terminal_observation"].shape == (OBS_SIZE,)
        assert [entry["seed"] for entry in env.episode_log] == [1000, 1001]
        observation, _, dones, _ = env.step(np.array([0, 0]))  # the next episode runs
        assert not dones.any()
    finally:
        env.close()


def test_tiny_training_run_saves_loadable_checkpoints(toy_scenario, tmp_path):
    config = EnvConfig(toy_scenario.net_file, toy_scenario.route_file, end_s=60)
    settings = PPOSettings(n_steps=8, batch_size=8, n_epochs=1)
    result = train(config=config, run=0, out_dir=tmp_path / "run0", budget=48,
                   n_simulations=2, settings=settings)  # fmt: skip
    assert [steps for steps, _ in result.checkpoints] == [12, 24, 36, 48]
    record = json.loads(result.settings_json.read_text())
    assert record["budget_agent_steps"] == 48 and record["hyperparameter_settings_tried"] == 1
    policy = load_ppo_policy(result.checkpoints[-1][1])
    actions = policy(np.zeros((3, OBS_SIZE), dtype=np.float32))
    assert actions.shape == (3,) and set(actions.tolist()) <= {0, 1}
    found = find_checkpoints(tmp_path)
    assert [(c.run, c.steps) for c in found] == [(0, 12), (0, 24), (0, 36), (0, 48)]


def test_checkpoint_selection_picks_the_lowest_validation_delay():
    from omniflow.metrics.core import RunMetrics

    def run(name: str, seed: int, delay: float) -> RunMetrics:
        return RunMetrics("peak", name, seed, 10, 10, 0, 0, delay, 0.0, 0.0, 0.0, 0, 0, 0)

    checkpoints = [Checkpoint(0, 10, None), Checkpoint(0, 20, None), Checkpoint(1, 10, None)]
    runs = [run("rl-run0@10", s, 300) for s in (1, 2)] + [run("rl-run0@20", s, 200) for s in (1, 2)]
    runs += [run("rl-run1@10", s, 250) for s in (1, 2)]
    selection = select_checkpoints(runs, checkpoints)
    assert selection[0][0].steps == 20 and selection[0][1] == 200
    assert selection[1][0].steps == 10
