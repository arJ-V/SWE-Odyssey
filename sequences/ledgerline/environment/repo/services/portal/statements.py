"""Statements as the portal shows them: the newest object of the day in s3://ll-statements."""

from __future__ import annotations

import json

from common import aws, settings


def find(account_id: str, date: str) -> dict | None:
    s3 = aws.client("s3")
    prefix = f"statements/{account_id}/{date}"
    listed = s3.list_objects_v2(Bucket=settings.STATEMENTS_BUCKET, Prefix=prefix).get("Contents", [])
    candidates = [item for item in listed if item["Key"].endswith(".json")]
    if not candidates:
        return None
    newest = max(candidates, key=lambda item: item["LastModified"])
    body = s3.get_object(Bucket=settings.STATEMENTS_BUCKET, Key=newest["Key"])["Body"].read()
    return {"key": newest["Key"], "statement": json.loads(body)}
