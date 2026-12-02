"""Reads model/status_graph.yaml and answers questions about statuses and transitions."""

from __future__ import annotations

from pathlib import Path

from common import yamlite

_PATH = Path(__file__).resolve().with_name("status_graph.yaml")
_graph: dict = {}


def graph() -> dict:
    if not _graph:
        _graph.update(yamlite.load_file(_PATH))
    return _graph


def statuses() -> list[str]:
    return list(graph()["statuses"])


def is_status(name) -> bool:
    return isinstance(name, str) and name in graph()["statuses"]


def allows(current: str | None, new: str) -> bool:
    """May a parcel whose status is `current` (None: no state yet) move to `new`?"""
    if not is_status(new):
        return False
    if current is None:
        return new in (graph().get("initial") or [])
    return new in (graph()["transitions"].get(current) or [])


def attribute(status: str, name: str, default=None):
    return (graph()["statuses"].get(status) or {}).get(name, default)


def legacy_code(status: str) -> str | None:
    return attribute(status, "legacy")


def is_retained(status: str) -> bool:
    return bool(attribute(status, "retained", False))
