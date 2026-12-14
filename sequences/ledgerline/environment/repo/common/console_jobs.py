"""Calling the console's jobs: changes that are not on AdminAPI (docs/runbooks/console-lifecycle.md).

AdminAPI's routes are the ones the console's web front end and other teams' tools call; they
change with an API release (ADR-0007). Merchant lifecycle changes (status, KYC review, opening
and closing merchant accounts) are operator work done from `bin/ledgerctl`, so they are jobs of
`ll-console`, invoked directly:

    {"console_job": "<name>", "operator": "<team>", "body": {...}}

and answered with {"status": <HTTP-like status>, "body": {...}}. The console checks the team the
same way as for an API request (the teams in /ledgerline/console/operators), applies the same
rules and writes the same audit (`console_audit`, subject `merchant:<merchant id>`).
"""

from __future__ import annotations

import json

from common import aws

FUNCTION = "ll-console"


def call(job: str, body: dict, *, operator: str) -> tuple[int, dict]:
    """(status, body) of one job. A failure of the function itself is a 500 with its error."""
    answer = aws.client("lambda").invoke(FunctionName=FUNCTION, Payload=json.dumps(
        {"console_job": job, "operator": operator, "body": body}).encode())
    payload = json.loads(answer["Payload"].read() or b"{}")
    if answer.get("FunctionError"):
        return 500, {"error": "console_failed", "detail": payload.get("errorMessage", payload)}
    return int(payload.get("status", 500)), payload.get("body") or {}


def subject(merchant_id: str) -> str:
    """The audit subject of a merchant's lifecycle changes."""
    return f"merchant:{merchant_id}"
