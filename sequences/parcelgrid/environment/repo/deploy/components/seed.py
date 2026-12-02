"""Data: the reference data set, then every registered backfill and projection rebuild.

Loads the reference parcels once (pg-seeder skips a data set that is already there), then runs
each backfill and rebuilds each projection in projections/registry.yaml. Backfills and rebuilds
are idempotent, so this component is safe to deploy at any time.
"""

import support
from common import names, yamlite

ORDER = 90


def deploy() -> None:
    support.ensure_service_function(names.SEEDER, "seeder", timeout=300, memory=256)
    for attempt in (1, 2, 3):          # the load is idempotent: a failed one is simply run again
        try:
            loaded = support.run_function(names.SEEDER, {"action": "load"})
            break
        except RuntimeError as exc:
            if attempt == 3:
                raise
            support.log(f"reference data: load failed, trying again ({str(exc)[:200]})")
    support.log(f"reference data: {loaded}")
    registry = (yamlite.load_file(support.REPO / "projections" / "registry.yaml") or {}).get("projections") or {}
    for kind in ("backfill", "projection"):
        for name, entry in registry.items():
            if entry.get("kind") == kind:
                support.log(f"{kind} {name}: {support.run_rebuild(names.REBUILDER, name)}")
