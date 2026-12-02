"""Reads projections/registry.yaml and loads the functions it names."""

from __future__ import annotations

import importlib
from pathlib import Path

from common import yamlite

_PATH = Path(__file__).resolve().with_name("registry.yaml")
_entries: dict = {}
_functions: dict = {}


def entries() -> dict:
    if not _entries:
        _entries.update((yamlite.load_file(_PATH) or {}).get("projections") or {})
    return _entries


def names(kind: str | None = None) -> list[str]:
    return [name for name, entry in entries().items() if kind is None or entry.get("kind") == kind]


def function(reference: str):
    """The function a `module:function` reference names."""
    if reference not in _functions:
        module, _, attribute = reference.partition(":")
        _functions[reference] = getattr(importlib.import_module(module), attribute)
    return _functions[reference]


def handlers() -> list:
    """The stream handler of every projection, in registry order."""
    return [function(entry["handler"]) for entry in entries().values()
            if entry.get("kind") == "projection" and entry.get("handler")]


def rebuild(name: str):
    if name not in entries():
        raise KeyError(f"{name!r} is not in projections/registry.yaml (known: {', '.join(entries())})")
    return function(entries()[name]["rebuild"])
