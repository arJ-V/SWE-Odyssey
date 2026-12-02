"""Fault drills: make one step of a tenant's lifecycle fail or stall, on purpose.

A drill is a JSON document in the parameter names.fault_parameter(tenant_id):

    {"op": "ensure", "kind": "secret", "mode": "fail", "at": "after", "times": 1}

    op, kind   the step to hit (kind is omitted for steps that have none)
    mode       "fail" raises InjectedFault; "delay" sleeps for `seconds` and carries on
    at         "before" the step does anything, or "after" it has acted but before its result is
               recorded (default "after")
    times      how many more times the drill fires; each hit counts it down, and at zero the
               drill is spent

See docs/runbooks/fault-drills.md.
"""

from __future__ import annotations

import json
import time

from common import aws
from common.log import log
from tenancy import names


class InjectedFault(Exception):
    pass


def hit(tenant_id: str, op: str, kind: str | None, at: str) -> None:
    ssm = aws.client("ssm")
    name = names.fault_parameter(tenant_id)
    try:
        drill = json.loads(ssm.get_parameter(Name=name)["Parameter"]["Value"])
    except Exception as exc:
        if aws.error_code(exc) == "ParameterNotFound" or isinstance(exc, ValueError):
            return
        raise
    times = int(drill.get("times", 1))
    if (drill.get("op") != op or drill.get("kind") != kind or drill.get("at", "after") != at or times <= 0):
        return
    drill["times"] = times - 1
    ssm.put_parameter(Name=name, Value=json.dumps(drill), Type="String", Overwrite=True)
    log("fault_drill", tenant_id=tenant_id, op=op, kind=kind, at=at, mode=drill.get("mode", "fail"))
    if drill.get("mode", "fail") == "delay":
        time.sleep(min(float(drill.get("seconds", 5)), 20))
        return
    raise InjectedFault(f"fault drill: {op} {kind or ''} ({at})".strip())
