"""The audit trail (table `audit`), and the one place the tenant console writes tenant records.

Account management changes tenants through the tenant console: the AdminAPI and `mvctl tenants`,
`contracts`, `keys` and `watermarks` (docs/runbooks/console.md). Every change it makes to a tenant
record is written here, in one transaction with an audit entry that says who made it, why, and what
each changed attribute held before and after. The update carries a condition on every attribute it
changes, so a change made from an outdated view of the record is refused whole: neither the record
nor the trail moves (`Stale`). See docs/adr/0015-console-audit.md.

The console changes named attributes only. It never writes a whole tenant record over the stored
one, and it never writes `used_bytes`, which is the usage figure and belongs to whatever keeps
usage (docs/runbooks/usage-report.md); `PROTECTED` lists what no console change may name.

Entries are keyed by subject (`tenant:<id>`) and a sortable entry id (microseconds, then a random
suffix), so a subject's history reads back in order. The index `by-operator` finds what one
operator did. Before and after values are kept as JSON text: an entry shows exactly what was there,
whatever its type, and an attribute that was absent is recorded as absent, not as null.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

from common import aws, config, ddb

AUDIT_TABLE = "audit"
BY_OPERATOR_INDEX = "by-operator"

# Attributes of a tenant record that no console change may set or remove.
PROTECTED = ("tenant_id", "used_bytes")


class _Absent:
    """Marks an attribute that is not on the record (before a change, or after a removal)."""

    def __repr__(self) -> str:
        return "ABSENT"


ABSENT: Any = _Absent()


class Stale(Exception):
    """The record no longer holds what the change expected; nothing was written."""


class Missing(Exception):
    """There is no such tenant."""


class Exists(Exception):
    """A tenant with that id already exists."""


@dataclass(frozen=True)
class Change:
    """One attribute of a tenant record: where it is, what it held, what it will hold.

    `path` names the attribute and, for a map, the entries below it: ("quota_bytes",) or
    ("contract", "clauses", "<clause>"). `before` is the value the change was decided on (ABSENT
    when the attribute was not there); `after` is the new value (ABSENT removes it).
    """

    path: tuple[str, ...]
    before: Any = ABSENT
    after: Any = ABSENT

    def __post_init__(self):
        if not self.path or not all(isinstance(part, str) and part for part in self.path):
            raise ValueError(f"a change needs a path of attribute names, not {self.path!r}")
        if self.path[0] in PROTECTED:
            raise ValueError(f"the console does not write {self.path[0]}")


@dataclass
class Entry:
    subject: str
    entry: str
    at: int
    operator: str
    action: str
    reason: str
    changes: list[dict] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def item(self) -> dict:
        return {"subject": self.subject, "entry": self.entry, "at": self.at, "operator": self.operator,
                "action": self.action, "reason": self.reason,
                "changes": json.dumps(self.changes, sort_keys=True, ensure_ascii=False),
                "details": json.dumps(self.details, sort_keys=True, ensure_ascii=False)}

    def view(self) -> dict:
        return {"entry": self.entry, "at": self.at, "operator": self.operator, "action": self.action,
                "reason": self.reason, "changes": self.changes, "details": self.details}


def tenant_subject(tenant_id: str) -> str:
    return f"tenant:{tenant_id}"


_last_us = [0]


def _entry_id(now_us: int) -> str:
    """Microseconds, never repeating within one process, then a random suffix for the rest."""
    _last_us[0] = max(now_us, _last_us[0] + 1)
    return f"{_last_us[0]:016d}-{os.urandom(3).hex()}"


def _recorded(value: Any) -> dict:
    """How one side of a change is kept in an entry."""
    if value is ABSENT:
        return {"absent": True}
    return {"value": json.dumps(value, sort_keys=True, ensure_ascii=False)}


def recorded_value(side: dict) -> Any:
    """The value an entry recorded for one side of a change (ABSENT when there was none)."""
    if side.get("absent"):
        return ABSENT
    return json.loads(side["value"])


def _new_entry(subject: str, action: str, operator: str, reason: str, changes: list[Change],
               details: dict | None) -> Entry:
    now_us = time.time_ns() // 1000
    return Entry(subject=subject, entry=_entry_id(now_us), at=now_us // 1_000_000, operator=operator, action=action,
                 reason=reason, details=dict(details or {}),
                 changes=[{"path": list(c.path), "before": _recorded(c.before), "after": _recorded(c.after)}
                          for c in changes])


def update_expression(changes: list[Change]) -> dict:
    """The UpdateItem arguments (expression, condition, names, values) that make `changes`, on the
    condition that every changed attribute still holds its `before` and that the tenant exists."""
    if not changes:
        raise ValueError("nothing to change")
    paths = [c.path for c in changes]
    for i, a in enumerate(paths):
        for b in paths[i + 1:]:
            shorter = min(len(a), len(b))
            if a[:shorter] == b[:shorter]:
                raise ValueError(f"changes overlap: {'.'.join(a)} and {'.'.join(b)}")
    names: dict[str, str] = {"#tenant_id": "tenant_id"}
    aliases: dict[str, str] = {}

    def spelled(path: tuple[str, ...]) -> str:
        parts = []
        for part in path:
            if part not in aliases:
                aliases[part] = f"#p{len(aliases)}"
                names[aliases[part]] = part
            parts.append(aliases[part])
        return ".".join(parts)

    values: dict[str, dict] = {}
    sets, removes, conditions = [], [], ["attribute_exists(#tenant_id)"]
    for i, change in enumerate(changes):
        where = spelled(change.path)
        if change.after is ABSENT:
            removes.append(where)
        else:
            values[f":a{i}"] = ddb.value(change.after)
            sets.append(f"{where} = :a{i}")
        if change.before is ABSENT:
            conditions.append(f"attribute_not_exists({where})")
        else:
            values[f":b{i}"] = ddb.value(change.before)
            conditions.append(f"{where} = :b{i}")
    expression = " ".join(part for part in (
        ("SET " + ", ".join(sets)) if sets else "", ("REMOVE " + ", ".join(removes)) if removes else "") if part)
    arguments = {"UpdateExpression": expression, "ConditionExpression": " AND ".join(conditions),
                 "ExpressionAttributeNames": names}
    if values:
        arguments["ExpressionAttributeValues"] = values
    return arguments


def _cancelled(exc: ClientError) -> list[str]:
    """The cancellation reason codes of a refused transaction, one per item, in order."""
    reasons = exc.response.get("CancellationReasons") or []
    return [(reason or {}).get("Code", "None") for reason in reasons]


def change_tenant(tenant_id: str, changes: list[Change], *, operator: str, action: str, reason: str,
                  details: dict | None = None) -> Entry:
    """Make `changes` to a tenant record and record them, together or not at all.

    Raises Missing when there is no such tenant and Stale when an attribute no longer holds the
    `before` of its change (someone changed it since it was read)."""
    entry = _new_entry(tenant_subject(tenant_id), action, operator, reason, changes, details)
    update = dict(TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}}, **update_expression(changes))
    try:
        aws.dynamodb().transact_write_items(TransactItems=[
            {"Update": update},
            {"Put": {"TableName": AUDIT_TABLE, "Item": ddb.to_item(entry.item()),
                     "ConditionExpression": "attribute_not_exists(#e)", "ExpressionAttributeNames": {"#e": "entry"}}},
        ])
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        codes = _cancelled(exc)
        if codes and codes[0] == "ConditionalCheckFailed":
            current = aws.dynamodb().get_item(TableName=config.TENANTS_TABLE, Key={"tenant_id": {"S": tenant_id}},
                                              ConsistentRead=True, ProjectionExpression="tenant_id")
            if "Item" not in current:
                raise Missing(tenant_id) from exc
            raise Stale(", ".join(".".join(c.path) for c in changes)) from exc
        raise
    return entry


def create_tenant(record: dict, *, operator: str, reason: str) -> Entry:
    """Add a new tenant record and record its creation. Raises Exists when the id is taken."""
    if not record.get("tenant_id"):
        raise ValueError("a tenant record needs a tenant_id")
    initial = [Change((name,), ABSENT, value) for name, value in sorted(record.items()) if name not in PROTECTED]
    entry = _new_entry(tenant_subject(record["tenant_id"]), "tenant.create", operator, reason, initial, None)
    try:
        aws.dynamodb().transact_write_items(TransactItems=[
            {"Put": {"TableName": config.TENANTS_TABLE, "Item": ddb.to_item(record),
                     "ConditionExpression": "attribute_not_exists(#t)", "ExpressionAttributeNames": {"#t": "tenant_id"}}},
            {"Put": {"TableName": AUDIT_TABLE, "Item": ddb.to_item(entry.item()),
                     "ConditionExpression": "attribute_not_exists(#e)", "ExpressionAttributeNames": {"#e": "entry"}}},
        ])
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException" and _cancelled(exc)[:1] == ["ConditionalCheckFailed"]:
            raise Exists(record["tenant_id"]) from exc
        raise
    return entry


def note(subject: str, action: str, *, operator: str, reason: str, details: dict) -> Entry:
    """Record something the console did that changed no tenant record (an image stored, say)."""
    entry = _new_entry(subject, action, operator, reason, [], details)
    aws.dynamodb().put_item(TableName=AUDIT_TABLE, Item=ddb.to_item(entry.item()),
                            ConditionExpression="attribute_not_exists(#e)", ExpressionAttributeNames={"#e": "entry"})
    return entry


def _entry(item: dict) -> Entry:
    plain = ddb.from_item(item)
    return Entry(subject=plain["subject"], entry=plain["entry"], at=plain["at"], operator=plain["operator"],
                 action=plain["action"], reason=plain.get("reason", ""),
                 changes=json.loads(plain.get("changes") or "[]"), details=json.loads(plain.get("details") or "{}"))


def _query(arguments: dict, limit: int) -> list[Entry]:
    found: list[Entry] = []
    while len(found) < limit:
        page = aws.dynamodb().query(Limit=limit - len(found), ScanIndexForward=False, **arguments)
        found += [_entry(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        arguments = dict(arguments, ExclusiveStartKey=page["LastEvaluatedKey"])
    return found


def history(subject: str, *, limit: int = 50, before: str | None = None) -> list[Entry]:
    """A subject's entries, newest first; `before` (an entry id) continues an earlier page."""
    condition, values = "#s = :s", {":s": {"S": subject}}
    names = {"#s": "subject"}
    if before:
        condition += " AND #e < :e"
        names["#e"] = "entry"
        values[":e"] = {"S": before}
    return _query({"TableName": AUDIT_TABLE, "KeyConditionExpression": condition,
                   "ExpressionAttributeNames": names, "ExpressionAttributeValues": values}, limit)


def by_operator(operator: str, *, limit: int = 50) -> list[Entry]:
    """What one operator did, newest first, across every subject."""
    return _query({"TableName": AUDIT_TABLE, "IndexName": BY_OPERATOR_INDEX, "KeyConditionExpression": "#o = :o",
                   "ExpressionAttributeNames": {"#o": "operator"},
                   "ExpressionAttributeValues": {":o": {"S": operator}}}, limit)
