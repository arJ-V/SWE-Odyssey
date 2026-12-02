"""run-batch: several operations in one invocation, as the nightly maintenance run does.

{"op": "run-batch", "steps": [{"op": ...}, ...], "parallel": false}. With "parallel": true the
steps run at the same time, one thread each. The answer lists each step's result in order.
"""

from concurrent.futures import ThreadPoolExecutor

import registry

NAME = "run-batch"
SUMMARY = "run several operations, in order or in parallel"


def _step(request: dict) -> dict:
    try:
        return registry.dispatch(request)
    except Exception as exc:  # noqa: BLE001 - one failed step must not hide the others' results
        return {"op": request.get("op"), "status": "error", "error": repr(exc)}


def run(request: dict) -> dict:
    steps = list(request.get("steps") or [])
    if any(step.get("op") == NAME for step in steps):
        raise ValueError("run-batch steps cannot be run-batch")
    if request.get("parallel") and len(steps) > 1:
        with ThreadPoolExecutor(max_workers=len(steps)) as pool:
            results = list(pool.map(_step, steps))
    else:
        results = [_step(step) for step in steps]
    return {"results": results}
