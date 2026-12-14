"""The plugin directory of bin/ledgerctl (README.md in this directory).

bin/ledgerctl calls register(sub) once, after its own subcommands, with its top-level subparsers.
Every module here whose name does not start with "_" is loaded in name order and must define

    register(sub) -> None        add its subcommands to `sub` (argparse subparsers)

A plugin's command sets `run` (a function of the parsed arguments returning the exit status), as
ledgerctl's own commands do; `--as` names the console team, which ledgerctl checks for every
command. Two plugins cannot register the same command name: argparse refuses, and ledgerctl
stops before running anything.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def plugins() -> list[Path]:
    return [path for path in sorted(HERE.glob("*.py")) if not path.name.startswith("_")]


def load(path: Path):
    spec = importlib.util.spec_from_file_location(f"ledgerctl_plugins.{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "register", None)):
        raise SystemExit(f"bin/ledgerctl.d/{path.name} must define register(sub)")
    return module


def register(sub) -> list[str]:
    """Load every plugin into `sub`; returns the plugins' names."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    names = []
    for path in plugins():
        load(path).register(sub)
        names.append(path.stem)
    return names
