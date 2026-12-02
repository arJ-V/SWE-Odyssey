"""Reads the resource manifest (tenancy/resources.yaml). For tools and the deploy, not for functions:
a function is told which kind to handle by the state machine that invokes it."""

from __future__ import annotations

from pathlib import Path

import yaml

PATH = Path(__file__).resolve().parent / "resources.yaml"


def load(path: Path | None = None) -> dict:
    return yaml.safe_load((path or PATH).read_text()) or {}


def kinds(path: Path | None = None) -> list[str]:
    return [entry["kind"] for entry in load(path).get("kinds", [])]


def machines(path: Path | None = None) -> list[dict]:
    return list(load(path).get("machines", []))
