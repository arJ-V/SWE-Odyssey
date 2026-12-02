"""Import helpers for the unit tests: a function's modules are importable the way they are inside its zip."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def service_path(name: str) -> None:
    for entry in (str(REPO), str(REPO / "services" / name)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    for module in ("metrics_table", "handler"):
        sys.modules.pop(module, None)
