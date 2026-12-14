"""Resuming a run from a checkpoint (ADR 0006; docs/runbooks/resume-a-run.md).

``resume(run)`` picks the run's latest checkpoint that kept optimizer state, restores the fields
of ckpt/schema.yaml in their restore order, rebuilds the readers' positions and continues from the
checkpoint's step with the run's recorded recipe.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from nanolm.data import sampler
from nanolm.registry import artifacts, db, records
from nanolm.train import checkpoint
from nanolm.train.cursor import Positions
from nanolm.train.recipes import DEFAULTS
from nanolm.train.trainer import Trainer


class ResumeError(RuntimeError):
    pass


def resumable_checkpoint(run_name: str) -> dict:
    rows = [r for r in records.checkpoints(run_name) if r["has_optimizer"]]
    if not rows:
        raise ResumeError(f"run {run_name} has no checkpoint with optimizer state")
    return max(rows, key=lambda r: (r["step"] or 0, r["created_at"]))


def replay_positions(recipe: dict, step: int, spec: dict | None) -> Positions:
    """The readers' positions after ``step`` steps, by replaying the sampler."""
    positions = Positions()
    batch = int(recipe["batch"])
    if recipe["kind"] == "sft":
        positions[recipe["data"]] = step * batch
        return positions
    for s in range(step):
        for name in sampler.choose(int(recipe["seed"]), s, spec, batch):
            positions.take(name)
    return positions


def restore(state: dict, recipe: dict, run_name: str, *, register: bool = False, log=None) -> Trainer:
    """A trainer in the state a checkpoint recorded."""
    if state.get("optimizer") is None:
        raise ResumeError("the checkpoint has no optimizer state: it cannot be resumed")
    trainer = Trainer(recipe, run_name, register=register, log=log)
    trainer.model.load_state_dict(state["model"])
    trainer.optimizer.load_state_dict(state["optimizer"])
    trainer.step = int(state["step"])
    trainer.positions = replay_positions(recipe, trainer.step, trainer.spec)
    return trainer


def resume(run_name: str, *, steps: int | None = None, register: bool = True, log=None) -> Trainer:
    run = records.run(run_name)
    recipe = {**DEFAULTS, **yaml.safe_load(run["recipe"])}
    row = resumable_checkpoint(run_name)
    state = checkpoint.from_bytes(artifacts.get(row["artifact"]))
    trainer = restore(state, recipe, run_name, register=False, log=log)
    trainer.register = register
    if register:
        db.execute("UPDATE lm.runs SET status = 'running' WHERE name = %s", (run_name,))
    todo = int(steps if steps is not None else int(recipe["steps"]) - trainer.step)
    trainer.train(todo)
    if register:
        done = trainer.step >= int(recipe["steps"])
        trainer.finish("finished" if done else "paused", final=done)
    return trainer


def resume_file(path: Path, recipe: dict, *, steps: int, out_dir: Path | None = None, save_every: int = 0,
                log=None) -> Trainer:
    """Resume a local checkpoint file without touching the registry (check-resume)."""
    state = checkpoint.read_file(path)
    trainer = restore(state, recipe, state.get("run") or recipe.get("name", "local"), log=log)
    trainer.train(steps, out_dir=out_dir, save_every=save_every)
    return trainer
