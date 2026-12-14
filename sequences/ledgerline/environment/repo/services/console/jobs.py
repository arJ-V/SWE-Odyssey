"""The console's jobs: lifecycle changes invoked on ll-console directly (common/console_jobs.py).

    {"console_job": "merchant.suspend", "operator": "risk", "body": {...}}  ->  {"status": 200, "body": {...}}

The team is checked against /ledgerline/console/operators exactly as for an AdminAPI request, and
a refusal by the rules is answered like the API answers one: an HTTP status and
{"error": <code>, "detail": <text>}. Anything else that goes wrong fails the invocation.
"""

from __future__ import annotations

import logging

import accounts_api
import kyc_api
import lifecycle_api
from audit import Invalid
from common import console_accounts, console_kyc, console_lifecycle

log = logging.getLogger()

JOBS = {
    "merchant.suspend": lifecycle_api.suspend,
    "merchant.reinstate": lifecycle_api.reinstate,
    "merchant.close": lifecycle_api.close,
    "account.open": accounts_api.open_account,
    "account.close": accounts_api.close_account,
    "kyc.move": kyc_api.move,
}

REFUSALS = (Invalid, console_lifecycle.Refused, console_kyc.Refused, console_accounts.Refused)


class JobRequest:
    """What a job function gets: the same attributes as an API request (handler.Request)."""

    def __init__(self, operator: str, body: dict):
        self.event = None
        self.operator = operator
        self.body = body
        self.path = {}
        self.query = {}


def _refusal(exc) -> dict:
    status = getattr(exc, "status", 409)
    return {"status": status, "body": {"error": exc.code, "detail": exc.detail}}


def run(event: dict, teams: set[str]) -> dict:
    name = event.get("console_job")
    job = JOBS.get(name)
    if job is None:
        return {"status": 404, "body": {"error": "unknown_job", "detail": f"jobs: {', '.join(sorted(JOBS))}"}}
    operator = str(event.get("operator") or "").strip()
    if operator not in teams:
        return {"status": 403, "body": {"error": "unknown_operator", "detail": "operator must name a console team"}}
    body = event.get("body")
    if not isinstance(body, dict):
        return {"status": 400, "body": {"error": "invalid_request", "detail": "body must be a JSON object"}}
    try:
        status, answer = job(JobRequest(operator, body))
    except REFUSALS as exc:
        log.info("console job %s by %s refused: %s", name, operator, exc)
        return _refusal(exc)
    log.info("console job %s by %s: %s", name, operator, status)
    return {"status": status, "body": answer}
