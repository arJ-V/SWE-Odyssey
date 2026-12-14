"""The file log of ll-processor-files (`processor_files`, docs/runbooks/processor-files.md).

One row per file key: kind, day, the SHA-256 of the body last processed, rows, counts, a summary for
fees and disputes, and the problem lines. A body already processed under its key is not processed
again; another body (a resent file) is, and the row keeps the earlier digests in `replaced`.
"""

from __future__ import annotations

import hashlib

from common import aws, settings, timeutil
from common.ledger_write import from_item, to_item

from processor_ledger import FILES_TABLE


def digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


def get(key: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=FILES_TABLE, Key={"file": {"S": key}}, ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def seen(key: str, body: str) -> dict | None:
    """The log row when this very body was processed already under this key."""
    row = get(key)
    return row if row and row.get("digest") == digest(body) and row.get("status") == "processed" else None


def record(key: str, kind: str, day: str, body: str, *, status: str, rows: int, counts: dict,
           problems: list[dict], summary: dict | None = None, detail: str | None = None) -> dict:
    before = get(key)
    replaced = list((before or {}).get("replaced") or [])
    if before and before.get("digest") and before["digest"] != digest(body):
        replaced.append({"digest": before["digest"], "processed_at": before.get("processed_at")})
    row = {"file": key, "kind": kind, "day": day, "digest": digest(body), "processed_at": timeutil.now_iso(),
           "status": status, "rows": rows, "counts": counts, "problems": problems[:50],
           "problem_count": len(problems), "replaced": replaced, "times": int((before or {}).get("times") or 0) + 1}
    if summary is not None:
        row["summary"] = summary
    if detail:
        row["detail"] = detail
    aws.client("dynamodb").put_item(TableName=FILES_TABLE, Item=to_item(row))
    return row


def all_files() -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": FILES_TABLE}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row.get("day", ""), row["file"]))


def body_of(key: str) -> str:
    return aws.client("s3").get_object(Bucket=settings.PROCESSOR_INBOUND_BUCKET, Key=key)["Body"].read().decode("utf-8")


def add_up(summary: dict, merchant_id: str, currency: str, values: dict) -> None:
    """Add `values` (integers) into summary[merchant][currency], never across currencies."""
    bucket = summary.setdefault(merchant_id or "-", {}).setdefault(currency, {})
    for name, value in values.items():
        bucket[name] = bucket.get(name, 0) + int(value)
