"""ll-console: the operator console behind AdminAPI (docs/runbooks/console.md).

Finance, risk, sales, legal and onboarding manage merchants, their terms and contract clauses,
and payout holds through it; `bin/ledgerctl` is its command-line client. Every request names the
operator's team in the `X-Operator` header (one of the teams in /ledgerline/console/operators),
and every change is written to `console_audit` with who made it, when, and what changed.
"""

from __future__ import annotations

import logging

import audit
import holds_api
import jobs
import merchants_api
import terms_api
from common import http, metrics, settings

log = logging.getLogger()
log.setLevel(logging.INFO)

# (HTTP method, API resource) -> function(request) returning (status, body)
ROUTES = {
    ("GET", "/merchants"): merchants_api.list_merchants,
    ("POST", "/merchants"): merchants_api.onboard,
    ("GET", "/merchants/{merchant_id}"): merchants_api.show,
    ("GET", "/terms/{merchant_id}"): terms_api.show,
    ("PUT", "/terms/{merchant_id}"): terms_api.update,
    ("PUT", "/terms/{merchant_id}/clauses"): terms_api.set_clauses,
    ("GET", "/holds"): holds_api.list_holds,
    ("POST", "/holds"): holds_api.place,
    ("GET", "/holds/{hold_id}"): holds_api.show,
    ("PUT", "/holds/{hold_id}"): holds_api.update,
    ("POST", "/holds/{hold_id}/lift"): holds_api.lift,
    ("GET", "/audit"): audit.list_entries,
}


class Request:
    def __init__(self, event: dict, operator: str, body: dict):
        self.event = event
        self.operator = operator
        self.body = body
        self.path = event.get("pathParameters") or {}
        self.query = event.get("queryStringParameters") or {}


def operators() -> set[str]:
    return {name.strip() for name in (settings.parameter(settings.OPERATORS_PARAMETER, "", max_age=30.0) or "").split(",")
            if name.strip()}


def lambda_handler(event, context):
    answer = handle(event or {})
    status = int(answer.get("statusCode") or answer.get("status") or 200)
    conflict = status == 409 and "changed_meanwhile" in str(answer.get("body"))
    metrics.emit("ll-console", {"ConsoleRequests": 1, "ConsoleConflicts": int(conflict)},
                 Kind="job" if "console_job" in (event or {}) else "api",
                 Outcome="conflict" if conflict else "ok" if status < 400 else "refused")
    return answer


def handle(event: dict) -> dict:
    if "console_job" in event:     # lifecycle jobs from bin/ledgerctl (jobs.py)
        return jobs.run(event, operators())
    route = ROUTES.get((event.get("httpMethod"), event.get("resource")))
    if route is None:
        return http.response(404, {"error": "not_found"})
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    operator = (headers.get("x-operator") or "").strip()
    if operator not in operators():
        return http.response(403, {"error": "unknown_operator", "detail": "X-Operator must name a console team"})
    try:
        body = http.json_body(event) if event.get("body") else {}
    except ValueError as exc:
        return http.response(400, {"error": "invalid_request", "detail": str(exc)})
    try:
        status, answer = route(Request(event, operator, body))
    except audit.Invalid as exc:
        return http.response(exc.status, {"error": exc.code, "detail": exc.detail})
    return http.response(status, answer)
