"""Who is calling the AdminAPI, and why.

Every AdminAPI request names its operator in the `X-Operator` header (`mvctl` sends the value of
`MV_OPERATOR`, or `<user>@<host>`). Every request that changes something also says why, in the
body's `reason`; the operator and the reason go into the audit entry of the change
(docs/adr/0015-console-audit.md). There is no change without both.
"""

from __future__ import annotations

import re

from common import audit, http

OPERATOR_HEADER = "x-operator"
OPERATOR = re.compile(r"^[A-Za-z0-9._@+-]{2,96}$")
MIN_REASON, MAX_REASON = 3, 500


def operator(event: dict) -> str:
    value = (http.header(event, OPERATOR_HEADER) or "").strip()
    if not value:
        raise http.ApiError(401, "operator_required", "send the X-Operator header")
    if not OPERATOR.match(value):
        raise http.ApiError(400, "bad_operator", "X-Operator is 2-96 letters, digits and ._@+-")
    return value


def reason(body: dict) -> str:
    """The reason given for a change: required, a few words at least, one line."""
    value = body.get("reason")
    if not isinstance(value, str) or len(value.strip()) < MIN_REASON:
        raise http.ApiError(400, "reason_required", "say why in `reason` (it goes into the audit trail)")
    if len(value) > MAX_REASON or any(ch in value for ch in "\r\n\t") or not value.isprintable():
        raise http.ApiError(400, "bad_reason", f"reason is one line of at most {MAX_REASON} characters")
    return value.strip()


def translate(exc: Exception) -> http.ApiError:
    """The API error for an audit outcome."""
    if isinstance(exc, audit.Missing):
        return http.ApiError(404, "unknown_tenant", "no such tenant")
    if isinstance(exc, audit.Stale):
        return http.ApiError(409, "stale", "the tenant changed since you read it; read it again and retry "
                                           f"({exc})")
    if isinstance(exc, audit.Exists):
        return http.ApiError(409, "tenant_exists", f"tenant {exc} already exists")
    raise exc
