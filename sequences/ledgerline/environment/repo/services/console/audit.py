"""The console's audit log (`console_audit`): one row per change, with the operator's team."""

from __future__ import annotations

import uuid

from common import aws, settings, timeutil
from common.ledger_write import from_item, to_item


class Invalid(Exception):
    def __init__(self, status: int, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.status, self.code, self.detail = status, code, detail


def record_op(actor: str, subject: str, action: str, detail: dict, at: str | None = None) -> dict:
    """A Put for a TransactWriteItems that records one change."""
    row = {"audit_id": f"aud_{uuid.uuid4().hex[:16]}", "actor": actor, "subject": subject, "action": action,
           "at": at or timeutil.now_iso(), "detail": detail}
    return {"Put": {"TableName": settings.AUDIT_TABLE, "Item": to_item(row)}}


def list_entries(request) -> tuple[int, dict]:
    subject = request.query.get("subject")
    if not subject:
        raise Invalid(400, "invalid_request", "subject is required (terms:<merchant> or hold:<hold id>)")
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.AUDIT_TABLE, "IndexName": settings.AUDIT_BY_SUBJECT,
                     "KeyConditionExpression": "subject = :s", "ExpressionAttributeValues": {":s": {"S": subject}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    return 200, {"subject": subject, "entries": sorted(out, key=lambda row: row["at"])}
