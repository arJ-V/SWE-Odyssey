"""mv-release: runs the release steps of this repository against the account (ADR 0011).

    {"action": "apply", "step": "0012_name"}   run deploy/releases/0012_name.py, then record it
    {"action": "applied"}                      the steps recorded in this environment

A release step is a module `NNNN_<name>.py` in this directory with a function `run() -> dict`
(what it did, for the record) and a one-line docstring. The release component of the deploy
(deploy/components/release.py) invokes this function once for each step that the environment
has not recorded yet, in number order. A step is recorded in the table `ops_applied` only after
it returned; one that raises is not recorded and runs again on the next deploy, so a step must be
safe to run again after a partial run.
"""

from __future__ import annotations

import importlib
import json
import re
import time
from decimal import Decimal

from common import aws, config, ddb

STEP = re.compile(r"^(\d{4})_[a-z0-9_]+$")


def applied() -> dict[str, dict]:
    items, args = {}, {"TableName": config.OPS_TABLE, "ConsistentRead": True}
    while True:
        page = aws.dynamodb().scan(**args)
        for item in page.get("Items", []):
            record = ddb.from_item(item)
            items[record["number"]] = record
        if "LastEvaluatedKey" not in page:
            return items
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def apply(name: str) -> dict:
    match = STEP.match(name or "")
    if not match:
        raise ValueError(f"{name!r} is not a release step name (NNNN_name)")
    number = match.group(1)
    done = applied().get(number)
    if done is not None:
        if done.get("name") != name:
            raise ValueError(f"release step number {number} was already used by {done.get('name')}; "
                             "numbers are never reused (docs/adr/0011-release-steps.md)")
        return {"step": name, "skipped": "already applied", "applied_at": done.get("applied_at")}
    module = importlib.import_module(name)
    started = time.time()
    summary = module.run() or {}
    record = {"number": number, "name": name, "description": (module.__doc__ or "").strip().splitlines()[0],
              "applied_at": int(time.time()), "seconds": Decimal(str(round(time.time() - started, 1))),
              "summary": json.dumps(summary, sort_keys=True, default=str)[:4000]}
    aws.dynamodb().put_item(TableName=config.OPS_TABLE, Item=ddb.to_item(record),
                            ConditionExpression="attribute_not_exists(#n)", ExpressionAttributeNames={"#n": "number"})
    return {"step": name, "applied": True, "summary": summary}


def handler(event, context):
    action = event.get("action")
    if action == "apply":
        return apply(event.get("step"))
    if action == "applied":
        return {"applied": sorted(applied().values(), key=lambda r: r["number"])}
    raise ValueError(f"unknown action {action!r}")
