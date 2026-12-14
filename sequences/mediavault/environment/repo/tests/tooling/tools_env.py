"""Importing the operator scripts of tools/ as they import each other (by plain name, tools/ on the path)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = str(REPO / "tools")


def tool(name: str):
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    sys.modules.pop(name, None)
    return importlib.import_module(name)
