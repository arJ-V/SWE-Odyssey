"""pg-rebuilder: runs one registered rebuild.

Invoked by `gridctl rebuild <name>` and by the seed component with {"name": "<registry name>",
"options": {...}}. Rebuilds write to the table, which only the functions' roles may do, so they
run here and not on a workstation.

One invocation is one round (projections/rounds.py): the rebuild function gets ROUND_SECONDS to
work in and says in its result whether it is `complete`. The caller invokes again until it is.
A round that fails is reported as not complete, with the `error`; rebuilds are idempotent, so
the caller may simply try another round.
"""

from __future__ import annotations

import time

from common import log
from projections import registry

ROUND_SECONDS = 75


def handler(event, context):
    name = (event or {}).get("name")
    options = dict((event or {}).get("options") or {})
    run = registry.rebuild(name)
    started = time.monotonic()
    options["deadline"] = started + ROUND_SECONDS
    try:
        result = dict(run(options) or {})
        result.setdefault("complete", True)
    except Exception as exc:  # noqa: BLE001 - the round is lost, the rebuild is not
        result = {"complete": False, "error": repr(exc)[:500]}
    seconds = round(time.monotonic() - started, 2)
    log.info("rebuild round done", name=name, seconds=seconds, **result)
    return {"name": name, "seconds": seconds, **result}
