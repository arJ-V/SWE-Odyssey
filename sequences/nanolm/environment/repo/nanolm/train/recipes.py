"""Recipes: what a run trains on and how (recipes/*.yaml; docs/runbooks/resume-a-run.md).

A recipe names a mixture (pretraining) or a dialog set and chat template (SFT), a tokenizer, a seed
and the optimisation settings. The recipe a run used is stored with the run, as run.
"""

from __future__ import annotations

from pathlib import Path

import yaml

RECIPES = Path(__file__).resolve().parents[2] / "recipes"

DEFAULTS = {"batch": 8, "lr": 3.0e-3, "min_lr": 3.0e-4, "warmup": 20, "weight_decay": 0.1, "grad_clip": 1.0,
            "checkpoint_every": 0, "optimizer_every": 0, "reload_mixture_every": 0, "betas": [0.9, 0.95]}


class RecipeError(ValueError):
    pass


def names() -> list[str]:
    return sorted(p.stem for p in RECIPES.glob("*.yaml"))


def load(name_or_path: str) -> dict:
    path = Path(name_or_path)
    if not path.suffix:
        path = RECIPES / f"{name_or_path}.yaml"
    if not path.is_file():
        raise RecipeError(f"no recipe {name_or_path} (recipes: {', '.join(names())})")
    return parse(path.read_text(), path.stem)


def parse(text: str, name: str | None = None) -> dict:
    recipe = {**DEFAULTS, **(yaml.safe_load(text) or {})}
    recipe.setdefault("name", name)
    if recipe.get("kind") not in ("pretrain", "sft"):
        raise RecipeError(f"recipe {recipe.get('name')}: kind must be pretrain or sft")
    if recipe["kind"] == "pretrain" and not recipe.get("mixture"):
        raise RecipeError(f"recipe {recipe['name']}: a pretraining recipe names a mixture")
    if recipe["kind"] == "sft" and not (recipe.get("data") and recipe.get("template")):
        raise RecipeError(f"recipe {recipe['name']}: an SFT recipe names its data and its template")
    for field in ("tokenizer", "seed", "steps"):
        if field not in recipe:
            raise RecipeError(f"recipe {recipe['name']}: missing {field}")
    return recipe


def dump(recipe: dict) -> str:
    return yaml.safe_dump(recipe, sort_keys=True)
