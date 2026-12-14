"""The release-step ledger (ADR-0013): which release steps this environment has applied."""

from __future__ import annotations

import re

from common import aws, settings
from common.ledger_write import from_item

STEP_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.py$")


def applied() -> dict[str, dict]:
    """step number ("0012") -> its ops_applied row."""
    ddb = aws.client("dynamodb")
    out, start = {}, None
    while True:
        arguments = {"TableName": settings.OPS_TABLE, "ConsistentRead": True}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        for item in page.get("Items", []):
            row = from_item(item)
            out[row["step"]] = row
        start = page.get("LastEvaluatedKey")
        if not start:
            return dict(sorted(out.items()))
