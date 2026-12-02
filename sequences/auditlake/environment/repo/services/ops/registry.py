"""Finds the operations in operations/ and runs one.

An operation module defines

    NAME = "vault-backup"              what callers put in {"op": ...}
    SUMMARY = "one line for `ping`"
    def run(request: dict) -> dict     the parameters are the other keys of the request
"""

import importlib
import pkgutil

import operations

_found: dict = {}


def all_operations() -> dict:
    if not _found:
        for info in pkgutil.iter_modules(operations.__path__):
            if info.name.startswith("_"):
                continue
            module = importlib.import_module(f"operations.{info.name}")
            _found[module.NAME] = module
    return _found


def dispatch(request: dict) -> dict:
    name = request.get("op")
    module = all_operations().get(name)
    if module is None:
        return {"op": name, "status": "error", "error": f"unknown operation {name!r}",
                "operations": sorted(all_operations())}
    return {"op": name, "status": "ok", **(module.run(request) or {})}
