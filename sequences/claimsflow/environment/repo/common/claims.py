"""The claims table. Every write to it is in this module (docs/adr/0002-claim-states.md).

    create(claim)                      a new claim in the initial state
    transition(claim_id, to, ...)      move a claim along the state graph
    annotate(claim_id, changes)        change attributes other than the state

A transition is validated against model/claim_states.yaml (the move must exist and the calling
function must be listed for it), written conditionally on the claim's `version`, and announced
as a ClaimStateChanged event on the bus, which is what fills the audit trail.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from functools import lru_cache

from botocore.exceptions import ClientError

from common import config, db, events, yamlish

STATE_ATTRIBUTES = ("state", "version")


class ClaimNotFound(Exception):
    pass


class ClaimExists(Exception):
    pass


class InvalidTransition(Exception):
    pass


class VersionConflict(Exception):
    pass


@lru_cache(maxsize=1)
def model() -> dict:
    return yamlish.load(config.ROOT / "model" / "claim_states.yaml")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def get(claim_id: str) -> dict:
    item = db.get(config.CLAIMS_TABLE, {"claim_id": claim_id})
    if item is None:
        raise ClaimNotFound(claim_id)
    return item


def allowed(source: str, target: str, actor: str) -> bool:
    return actor in ((model()["transitions"].get(source) or {}).get(target) or [])


def create(claim: dict) -> dict:
    actor = config.function_name()
    if actor not in model()["created_by"]:
        raise InvalidTransition(f"{actor} may not create claims")
    stamp = now()
    item = dict(claim, state=model()["initial"], version=1, created_at=stamp, updated_at=stamp)
    try:
        config.client("dynamodb").put_item(TableName=config.CLAIMS_TABLE, Item=db.to_item(item),
                                           ConditionExpression="attribute_not_exists(claim_id)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise ClaimExists(claim["claim_id"]) from None
        raise
    events.publish("ClaimStateChanged", {"claim_id": item["claim_id"], "from": None, "to": item["state"],
                                         "version": 1, "at": stamp, "actor": actor, "detail": {}})
    return item


def _update(claim_id: str, version: int, changes: dict) -> None:
    names, values, sets = {"#version": "version"}, {":expected": version, ":next": version + 1}, ["#version = :next"]
    for index, (key, value) in enumerate(changes.items()):
        names[f"#a{index}"], values[f":a{index}"] = key, value
        sets.append(f"#a{index} = :a{index}")
    try:
        config.client("dynamodb").update_item(
            TableName=config.CLAIMS_TABLE, Key=db.to_item({"claim_id": claim_id}),
            UpdateExpression="SET " + ", ".join(sets), ConditionExpression="#version = :expected",
            ExpressionAttributeNames=names, ExpressionAttributeValues=db.values(values))
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise VersionConflict(claim_id) from None
        raise


def transition(claim_id: str, to: str, *, changes: dict | None = None, detail: dict | None = None,
               attempts: int = 4) -> dict:
    """Move the claim to state `to` and return the claim as written.

    `changes` are other attributes to set in the same write; `detail` goes into the audit event.
    Raises InvalidTransition when the graph has no such move for the calling function.
    """
    actor = config.function_name()
    changes = dict(changes or {})
    if set(changes) & set(STATE_ATTRIBUTES):
        raise ValueError("state and version are set by transition() itself")
    for attempt in range(attempts):
        claim = get(claim_id)
        source = claim["state"]
        if not allowed(source, to, actor):
            raise InvalidTransition(f"{claim_id}: {source} -> {to} is not a move {actor} may make")
        stamp = now()
        try:
            _update(claim_id, int(claim["version"]), dict(changes, state=to, updated_at=stamp))
        except VersionConflict:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))
            continue
        version = int(claim["version"]) + 1
        events.publish("ClaimStateChanged", {"claim_id": claim_id, "from": source, "to": to, "version": version,
                                             "at": stamp, "actor": actor, "detail": db.plain(detail or {})})
        return dict(claim, **changes, state=to, version=version, updated_at=stamp)
    raise VersionConflict(claim_id)


def annotate(claim_id: str, changes: dict, *, attempts: int = 4) -> dict:
    """Set attributes that are not part of the state (a note, a derived figure)."""
    if set(changes) & set(STATE_ATTRIBUTES):
        raise ValueError("annotate() does not change the state; use transition()")
    for attempt in range(attempts):
        claim = get(claim_id)
        try:
            _update(claim_id, int(claim["version"]), dict(changes, updated_at=now()))
            return dict(claim, **changes, version=int(claim["version"]) + 1)
        except VersionConflict:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))
    raise VersionConflict(claim_id)
