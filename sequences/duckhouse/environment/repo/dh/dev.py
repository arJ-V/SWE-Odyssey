"""`dh dev-warehouse`: a warehouse built from nothing over the landing (or a sandbox's drops), for
development: seeds and every model, no production history and no release steps. It never touches the
working warehouse (DH_WAREHOUSE) or production's."""

from __future__ import annotations

import os
from pathlib import Path

from . import REPO, dbt


def run(to: str) -> int:
    target = Path(to)
    if not target.is_absolute():
        target = REPO / target
    target.parent.mkdir(parents=True, exist_ok=True)
    for path in (target, target.with_name(target.name + ".wal")):
        if path.exists():
            path.unlink()
    os.environ["DH_WAREHOUSE"] = str(target)
    code = dbt("seed")
    if code == 0:
        code = dbt("build", "--exclude", "resource_type:seed")
    print(f"dh dev-warehouse: {'built' if code == 0 else 'FAILED'} {target}")
    print(f"  DH_WAREHOUSE={target} bin/dh sql \"...\"")
    return code
