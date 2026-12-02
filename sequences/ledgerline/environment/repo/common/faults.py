"""Fault injection for game days and failure rehearsals (docs/runbooks/fault-injection.md).

A checkpoint is a named place in the code. Nothing happens there unless an operator has put a
fault description in SSM at /ledgerline/faults/<checkpoint>:

    {"account_id": "kestrel-main.pending", "remaining": 2}     raise InjectedFault the next two times
    {"account_id": "kestrel-main.pending", "delay_ms": 500}    pause for half a second each time

A fault applies only when the ledger account it names is among the accounts being touched. A
running function notices a new or removed fault within a second.
"""

from __future__ import annotations

import json
import time

from common import aws, settings

MAX_DELAY_MS = 5000


class InjectedFault(RuntimeError):
    pass


def parameter_name(checkpoint_name: str) -> str:
    return f"{settings.PARAMETER_ROOT}/faults/{checkpoint_name}"


def checkpoint(name: str, accounts) -> None:
    raw = settings.parameter(parameter_name(name), max_age=1.0)
    if not raw:
        return
    try:
        spec = json.loads(raw)
    except ValueError:
        return
    if not isinstance(spec, dict) or spec.get("account_id") not in set(accounts):
        return
    delay = spec.get("delay_ms")
    if isinstance(delay, int) and delay > 0:
        time.sleep(min(delay, MAX_DELAY_MS) / 1000)
    remaining = spec.get("remaining")
    if isinstance(remaining, int) and remaining > 0:
        spec["remaining"] = remaining - 1
        aws.client("ssm").put_parameter(Name=parameter_name(name), Value=json.dumps(spec), Type="String", Overwrite=True)
        settings.remember_parameter(parameter_name(name), json.dumps(spec))
        raise InjectedFault(f"injected fault at {name} for {spec['account_id']}")
