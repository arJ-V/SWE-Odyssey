"""The platform's deploy entry point (docs/runbooks/releases.md).

    dh deploy --all              production's copy if there is no warehouse yet, then seeds, releases
                                 (pre steps, the warehouse, post steps) and exports
    dh deploy --component NAME   one component: seeds, releases (pre steps, the warehouse, post steps),
                                 warehouse (the models only, as a nightly run builds them) or exports

The warehouse is production's: `--all` on a working copy without a warehouse file starts from a copy of
DH_PROD_WAREHOUSE and builds on it, so what the deploy does to production is what it does here. Without a
production warehouse (a sandbox), it builds from nothing.
"""

from __future__ import annotations

import shutil
import sys
import time

from . import dbt, export, ledger, prod_warehouse, release, warehouse

ORDER = ["seeds", "releases", "warehouse", "exports"]


def restore() -> None:
    target, prod = warehouse(), prod_warehouse()
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if prod.is_file():
        shutil.copyfile(prod, target)
        print(f"dh deploy: no warehouse at {target}; started from production's ({prod})", flush=True)
    else:
        print(f"dh deploy: no warehouse at {target} and no production warehouse at {prod}; building from nothing",
              flush=True)


def warehouse_build() -> int:
    return dbt("build", "--exclude", "resource_type:seed")


def releases(run: ledger.Run) -> tuple[int, list[str]]:
    """Pre steps, the warehouse, post steps. Refuses before changing anything when releases/ and the
    ledger disagree."""
    try:
        pending = release.plan()
    except release.Refused as exc:
        print(f"dh deploy: releases refused: {exc}", file=sys.stderr)
        return 2, []
    applied: list[str] = []
    try:
        applied += release.run_phase(pending, "pre", run)
        code = warehouse_build()
        if code != 0:
            print(f"dh deploy: warehouse failed (exit {code})", file=sys.stderr)
            return code, applied
        applied += release.run_phase(pending, "post", run)
    except release.Refused as exc:
        print(f"dh deploy: releases refused: {exc}", file=sys.stderr)
        return 2, applied
    except Exception as exc:  # a step's SQL failed: its transaction was rolled back
        print(f"dh deploy: release step failed: {str(exc).splitlines()[0]}", file=sys.stderr)
        return 1, applied
    return 0, applied


def component(name: str, run: ledger.Run) -> tuple[int, list[str]]:
    if name == "seeds":
        return dbt("seed"), []
    if name == "releases":
        return releases(run)
    if name == "warehouse":
        return warehouse_build(), []
    if name == "exports":
        return export.run(), []
    raise SystemExit(f"dh deploy: no component {name!r}")


def run(everything: bool, components: list[str]) -> int:
    if everything == bool(components):
        print("dh deploy: give --all or --component NAME", file=sys.stderr)
        return 2
    if everything:
        restore()
        names = ["seeds", "releases", "exports"]
    else:
        names = components
    record = ledger.Run("deploy")
    applied: list[str] = []
    for name in names:
        started = time.monotonic()
        print(f"dh deploy: {name} ...", flush=True)
        code, steps = component(name, record)
        applied += steps
        if code != 0:
            print(f"dh deploy: {name} failed (exit {code})", file=sys.stderr)
            record.finish(False, f"{name} failed" + (f"; applied {', '.join(applied)}" if applied else ""))
            return code
        print(f"dh deploy: {name} done in {time.monotonic() - started:.1f}s", flush=True)
    record.finish(True, ("applied " + ", ".join(applied)) if applied else "no release steps pending")
    return 0
