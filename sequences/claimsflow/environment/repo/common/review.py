"""Review tasks: the hand-off of a claim to an adjuster (docs/adr/0003-review-tasks.md).

A task row holds the claim id, the task number, the assignee, `heartbeat_at` and the task token of
the workflow step that is waiting for the decision. The token is how the decision gets back into
the workflow; it is stored here and nowhere else.
"""

from __future__ import annotations

import zlib
from functools import lru_cache

from common import claims, config, db, yamlish

OPEN, DONE, EXPIRED = "open", "done", "expired"


@lru_cache(maxsize=1)
def adjusters() -> dict:
    return yamlish.load(config.ROOT / "rules" / "adjusters.yaml")


def candidates(fraud_band: str | None) -> list[str]:
    rules = adjusters()
    if fraud_band == "high":
        return [name for name in rules["rotation"] if name in rules["senior"]]
    return list(rules["rotation"])


def first_assignee(claim_id: str, fraud_band: str | None) -> str:
    ring = candidates(fraud_band)
    return ring[zlib.crc32(claim_id.encode()) % len(ring)]


def next_assignee(previous: str, fraud_band: str | None) -> str:
    """The adjuster after `previous` in the rotation, among those who may take the claim."""
    ring, rotation = candidates(fraud_band), adjusters()["rotation"]
    start = rotation.index(previous) if previous in rotation else -1
    for step in range(1, len(rotation) + 1):
        name = rotation[(start + step) % len(rotation)]
        if name in ring:
            return name
    return ring[0]


def tasks(claim_id: str) -> list[dict]:
    return db.query(config.REVIEW_TASKS_TABLE, "claim_id", claim_id)


def latest(claim_id: str) -> dict | None:
    rows = tasks(claim_id)
    return rows[-1] if rows else None


def open_task(claim_id: str, *, assignee: str, task_token: str, **extra) -> dict:
    """Add the next task for the claim."""
    rows = tasks(claim_id)
    stamp = claims.now()
    task = dict(extra, claim_id=claim_id, task_no=(int(rows[-1]["task_no"]) + 1 if rows else 1), assignee=assignee,
                status=OPEN, task_token=task_token, heartbeat_at=stamp, created_at=stamp)
    config.client("dynamodb").put_item(TableName=config.REVIEW_TASKS_TABLE, Item=db.to_item(task),
                                       ConditionExpression="attribute_not_exists(claim_id)")
    return task


def set_status(task: dict, status: str, *, expect: str | None = None, **extra) -> None:
    names, values, sets = {"#s": "status"}, {":s": status}, ["#s = :s"]
    for index, (key, value) in enumerate(extra.items()):
        names[f"#a{index}"], values[f":a{index}"] = key, value
        sets.append(f"#a{index} = :a{index}")
    args = {}
    if expect is not None:
        args["ConditionExpression"] = "#s = :expected"
        values[":expected"] = expect
    config.client("dynamodb").update_item(
        TableName=config.REVIEW_TASKS_TABLE, Key=db.to_item({"claim_id": task["claim_id"], "task_no": task["task_no"]}),
        UpdateExpression="SET " + ", ".join(sets), ExpressionAttributeNames=names,
        ExpressionAttributeValues=db.values(values), **args)
