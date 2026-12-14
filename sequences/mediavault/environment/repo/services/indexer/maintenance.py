"""Operator actions of mv-indexer, for when the index and the catalog disagree.

Invoked directly (docs/runbooks/search.md); every action works on one tenant, named in the payload,
and answers {"ok": true, ...} or {"ok": false, "error", "message"}:

    {"action": "stats",   "tenant_id": "..."}                         documents, terms, truncated
    {"action": "check",   "tenant_id": "...", ["cursor": "..."]}      compare a page of the catalog
                                                                     with the index
    {"action": "reindex", "tenant_id": "...", ["asset_id": "..."], ["cursor": "..."]}
                                                                     make the index agree with the
                                                                     catalog, one asset or a page

Long walks are done a page at a time within a time budget (BUDGET_SEC); an answer with a `next`
cursor is continued by sending the same action with `"cursor": next`. A walk reads the catalog as
the pipeline's own tools do, a tenant's partition at a time; nothing here reads more than one
tenant per call, and nothing changes a record.
"""

from __future__ import annotations

import base64
import json
import time

import documents
import indexing
from common import aws, config, ddb, profiles, search_index

BUDGET_SEC = 20
PAGE = 100
# Ids listed per kind of difference in a check's answer (the counts are complete for the page).
SHOWN_IDS = 20


class OperatorError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code, self.message = code, message or code


def _tenant(event: dict) -> str:
    tenant_id = event.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id.startswith("t-"):
        raise OperatorError("bad_request", "tenant_id is required (one tenant per call)")
    return tenant_id


def _encode(key: dict | None) -> str | None:
    if not key:
        return None
    return base64.urlsafe_b64encode(json.dumps(key, sort_keys=True).encode()).decode()


def _decode(cursor) -> dict | None:
    if not cursor:
        return None
    try:
        key = json.loads(base64.urlsafe_b64decode(str(cursor).encode()))
    except ValueError as exc:
        raise OperatorError("bad_cursor", "the cursor is not one this action gave") from exc
    if not isinstance(key, dict):
        raise OperatorError("bad_cursor", "the cursor is not one this action gave")
    return key


def catalog_page(tenant_id: str, cursor: dict | None, *, attributes: tuple[str, ...] | None = None,
                 limit: int | None = None) -> tuple[list[dict], dict | None]:
    """A page of the tenant's records from the catalog (the base table's partition)."""
    names = {"#t": "tenant_id"}
    args: dict = dict(TableName=config.ASSETS_TABLE, KeyConditionExpression="#t = :t",
                      ExpressionAttributeValues={":t": {"S": tenant_id}}, Limit=limit or PAGE, ConsistentRead=True)
    if attributes:
        names.update({f"#a{i}": name for i, name in enumerate(attributes)})
        args["ProjectionExpression"] = ", ".join(f"#a{i}" for i in range(len(attributes)))
    if cursor:
        args["ExclusiveStartKey"] = cursor
    page = aws.dynamodb().query(ExpressionAttributeNames=names, **args)
    return [ddb.from_item(item) for item in page.get("Items", [])], page.get("LastEvaluatedKey")


def stats(event: dict) -> dict:
    tenant_id = _tenant(event)
    documents_, terms, truncated = 0, 0, 0
    for doc in search_index.iter_documents(tenant_id, attributes=("truncated", "terms")):
        documents_ += 1
        terms += len(doc.get("terms") or {})
        truncated += bool(doc.get("truncated"))
    return {"tenant_id": tenant_id, "documents": documents_, "terms": terms, "truncated": truncated,
            "searchable_in_full": documents_ <= search_index.MAX_DOCUMENTS}


def check(event: dict) -> dict:
    """Compare one page of the tenant's catalog with the index.

    missing: shown in the catalog, not indexed; extra: indexed, but hidden in the catalog;
    stale: indexed from an older state of the record (its version or state differ). A walk of
    the whole tenant also reports documents whose record no longer exists (`gone`) on its last
    page."""
    tenant_id = _tenant(event)
    cursor = _decode(event.get("cursor"))
    records, last = catalog_page(tenant_id, cursor, attributes=("asset_id", "state", "version"))
    docs = search_index.documents(tenant_id, [r["asset_id"] for r in records])
    found: dict[str, list[str]] = {"missing": [], "extra": [], "stale": []}
    for record in records:
        doc = docs.get(record["asset_id"])
        if documents.indexable(record):
            if doc is None:
                found["missing"].append(record["asset_id"])
            elif (doc.get("record_version"), doc.get("asset_state")) != (record.get("version"), record.get("state")):
                found["stale"].append(record["asset_id"])
        elif doc is not None:
            found["extra"].append(record["asset_id"])
    answer = {"tenant_id": tenant_id, "checked": len(records), "next": _encode(last)}
    if last is None and cursor is None:
        answer["gone"] = _gone(tenant_id)
    for name, ids in found.items():
        answer[name] = len(ids)
        answer[f"{name}_ids"] = ids[:SHOWN_IDS]
    return answer


def _gone(tenant_id: str) -> list[str]:
    """Documents of a tenant whose record does not exist (a one-page tenant only; reindex of the
    id removes it)."""
    held = {doc["entry"][len(search_index.DOC):] for doc in search_index.iter_documents(tenant_id)}
    records, _ = catalog_page(tenant_id, None, attributes=("asset_id",), limit=1000)
    return sorted(held - {r["asset_id"] for r in records})[:SHOWN_IDS]


def reindex(event: dict) -> dict:
    """Refresh one asset, or walk the tenant's catalog a page at a time and refresh every asset."""
    tenant_id = _tenant(event)
    registry = profiles.load_all()
    if event.get("asset_id"):
        return dict(indexing.refresh(tenant_id, str(event["asset_id"]), registry), tenant_id=tenant_id)
    cursor = _decode(event.get("cursor"))
    deadline = time.monotonic() + BUDGET_SEC
    outcomes: dict[str, int] = {}
    while True:
        records, cursor = catalog_page(tenant_id, cursor, attributes=("asset_id",))
        if records:
            for outcome, count in indexing.refresh_many(tenant_id, [r["asset_id"] for r in records], registry)["outcomes"].items():
                outcomes[outcome] = outcomes.get(outcome, 0) + count
        if cursor is None or time.monotonic() > deadline:
            break
    return {"tenant_id": tenant_id, "outcomes": outcomes, "next": _encode(cursor)}


ACTIONS = {"stats": stats, "check": check, "reindex": reindex}


def run(event: dict) -> dict:
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": "unknown_action", "message": f"actions: {', '.join(sorted(ACTIONS))}"}
    try:
        return dict(action(event), ok=True)
    except OperatorError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001 - operators get the reason, not a stack trace
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
