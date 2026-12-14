"""``lmctl train check-resume``: does a resumed run train exactly as if it had never stopped?

Runs a recipe for ``steps`` steps straight, and again for ``at`` steps, saves a checkpoint file,
resumes it through the same code path as ``lmctl train resume`` and runs the rest. Nothing is
registered. Identical means: equal parameters, equal optimizer state and the same documents at
every step.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import torch

from nanolm.train import recipes, resume
from nanolm.train.trainer import run_recipe


def _equal_state(a, b, path="optimizer") -> list[str]:
    diffs = []
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return [f"{path}: keys differ"]
        for k in a:
            diffs += _equal_state(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return [f"{path}: lengths differ"]
        for i, (x, y) in enumerate(zip(a, b)):
            diffs += _equal_state(x, y, f"{path}[{i}]")
    elif isinstance(a, torch.Tensor) and isinstance(b, torch.Tensor):
        if a.shape != b.shape or not torch.equal(a, b):
            diffs.append(f"{path}: tensors differ")
    elif a != b:
        diffs.append(f"{path}: {a!r} != {b!r}")
    return diffs


def check(recipe_name: str, steps: int = 20, at: int = 10, log=None) -> tuple[bool, list[str]]:
    recipe = recipes.load(recipe_name)
    quiet = log or (lambda line: None)
    with tempfile.TemporaryDirectory(prefix="check-resume-") as tmp:
        straight = run_recipe(recipe, f"check-{recipe['name']}", steps=steps, out_dir=Path(tmp), save_every=at,
                              log=quiet)
        resumed = resume.resume_file(Path(tmp) / f"step_{at}.pt", recipe, steps=steps - at, log=quiet)
    diffs = []
    for (name, p), (_, q) in zip(straight.model.state_dict().items(), resumed.model.state_dict().items()):
        if not torch.equal(p, q):
            diffs.append(f"model.{name}: parameters differ")
    diffs += _equal_state(straight.optimizer.state_dict(), resumed.optimizer.state_dict())
    docs_a = [l.split(" docs ", 1)[1] for l in straight.lines if " docs " in l][at:]
    docs_b = [l.split(" docs ", 1)[1] for l in resumed.lines if " docs " in l]
    for i, (x, y) in enumerate(zip(docs_a, docs_b)):
        if x != y:
            diffs.append(f"step {at + i}: documents differ")
            break
    return not diffs, diffs
