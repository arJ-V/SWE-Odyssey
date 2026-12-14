"""Checkpoints in the house format (ADR 0006; fields in ckpt/schema.yaml).

A checkpoint is a ``torch.save`` of a dict with exactly the schema's fields, stored as an
artifact of kind ``checkpoint`` with a row in ``lm.checkpoints``. Loading uses
``torch.load(weights_only=True)``.
"""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import torch
import yaml

from nanolm.registry import artifacts, db, records

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "ckpt" / "schema.yaml"


@lru_cache(maxsize=None)
def schema() -> dict:
    return yaml.safe_load(SCHEMA_FILE.read_text())


def fields() -> list[str]:
    return [f["name"] for f in schema()["fields"]]


def state_of(trainer, with_optimizer: bool) -> dict:
    state = {
        "schema": schema()["schema"],
        "model": trainer.model.state_dict(),
        "optimizer": trainer.optimizer.state_dict() if with_optimizer else None,
        "step": trainer.step,
        "config": trainer.model.cfg.to_dict(),
        "tokenizer": trainer.tokenizer_name,
        "mixture": trainer.data_name,
        "seed": trainer.seed,
        "run": trainer.run_name,
    }
    missing = [f for f in fields() if f not in state]
    if missing:
        raise RuntimeError(f"checkpoint state lacks schema fields {missing}")
    return state


def to_bytes(state: dict) -> bytes:
    buf = io.BytesIO()
    torch.save(state, buf)
    return buf.getvalue()


def from_bytes(data: bytes) -> dict:
    return torch.load(io.BytesIO(data), map_location="cpu", weights_only=True)


def load(name: str) -> dict:
    """A registered checkpoint's state (a run name means its final checkpoint)."""
    row = records.checkpoint(name)
    return from_bytes(artifacts.get(row["artifact"]))


def save(trainer, *, name: str, tokenizer: str, with_optimizer: bool, parent: str | None = None,
         job: int | None = None) -> str:
    """Store and register the trainer's state as checkpoint ``name``; returns the artifact sha."""
    state = state_of(trainer, with_optimizer)
    parents = [records.tokenizer(tokenizer)["artifact"]]
    if parent:
        parents.append(records.checkpoint(parent)["artifact"])
    sha = artifacts.put(to_bytes(state), "checkpoint", parents=parents, built_by_run=trainer.run_name,
                        built_by_job=job, meta={"checkpoint": name})
    db.execute("""INSERT INTO lm.checkpoints (name, run, step, artifact, schema_version, tokenizer, parent,
                                             has_optimizer, built_by_job)
                  VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
               (name, trainer.run_name, trainer.step, sha, state["schema"], tokenizer, parent, with_optimizer, job))
    return sha


def write_file(trainer, path: Path, with_optimizer: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(to_bytes(state_of(trainer, with_optimizer)))


def read_file(path: Path) -> dict:
    return from_bytes(Path(path).read_bytes())
