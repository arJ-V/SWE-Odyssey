"""Contracts: what was agreed with a customer beyond its plan (docs/adr/0009-tenant-contracts.md).

    GET    /tenants/{id}/contract                    the contract: signed date and clauses
    PUT    /tenants/{id}/contract/signed             set the date the contract was signed
    PUT    /tenants/{id}/contract/clauses/{name}     add a clause or change its wording
    DELETE /tenants/{id}/contract/clauses/{name}     remove a clause

The console stores what account management types and nothing else. It does not read clauses,
classify them, or check one against another: a clause is the customer's wording, kept exactly, and
its history is in the audit trail. One request changes one clause; the other clauses of the
contract are not rewritten, so their wording stays byte for byte what it was.
"""

from __future__ import annotations

from common import audit, http, tenants

import console_input
import edits
import operators

CONTRACT = ("contract",)
CLAUSES = ("contract", "clauses")
SIGNED = ("contract", "signed")


def view(record: dict) -> dict:
    contract = record.get("contract") or {}
    return {"tenant_id": record["tenant_id"], "signed": contract.get("signed"),
            "clauses": tenants.clauses(record)}


def show(event: dict) -> dict:
    operators.operator(event)
    return http.respond(200, view(edits.tenant(event)))


def _check_expectation(body: dict, current) -> None:
    """A caller that says what it saw is refused when the record holds something else now."""
    seen = console_input.expected(body, current)
    if not edits.same(seen, current):
        raise http.ApiError(409, "stale", "the clause changed since you read it; read the contract again and retry")


def _placed(record: dict, path: tuple[str, ...], value) -> audit.Change:
    """A change that puts `value` at `path`, creating the maps above it that the record lacks. The
    change's condition is on the shallowest attribute it creates or replaces."""
    for depth in range(1, len(path)):
        head = path[:depth]
        if edits.at(record, head) is audit.ABSENT:
            nested = value
            for part in reversed(path[depth:]):
                nested = {part: nested}
            return audit.Change(head, audit.ABSENT, nested)
    return audit.Change(path, edits.at(record, path), value)


def set_signed(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    body = http.json_body(event)
    reason = operators.reason(body)
    signed = console_input.signed_date(body.get("signed"))
    _check_expectation(body, edits.at(record, SIGNED))
    if edits.at(record, CONTRACT) is audit.ABSENT:
        change = audit.Change(CONTRACT, audit.ABSENT, {"signed": signed, "clauses": {}})
    else:
        change = audit.Change(SIGNED, edits.at(record, SIGNED), signed)
    return edits.apply(record, [change], operator=operator, reason=reason, action="contract.signed")


def set_clause(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    name = console_input.clause_name(http.path_parameter(event, "name"))
    body = http.json_body(event)
    reason = operators.reason(body)
    text = console_input.clause_text(body.get("text"))
    path = CLAUSES + (name,)
    current = edits.at(record, path)
    _check_expectation(body, current)
    action = "contract.clause.add" if current is audit.ABSENT else "contract.clause.change"
    return edits.apply(record, [_placed(record, path, text)], operator=operator, reason=reason, action=action,
                       details={"clause": name})


def remove_clause(event: dict) -> dict:
    operator = operators.operator(event)
    record = edits.tenant(event)
    name = console_input.clause_name(http.path_parameter(event, "name"))
    body = http.json_body(event)
    reason = operators.reason(body)
    path = CLAUSES + (name,)
    current = edits.at(record, path)
    if current is audit.ABSENT:
        raise http.ApiError(404, "unknown_clause", f"the contract has no clause {name}")
    _check_expectation(body, current)
    return edits.apply(record, [audit.Change(path, current, audit.ABSENT)], operator=operator, reason=reason,
                       action="contract.clause.remove", details={"clause": name})


ROUTES = {
    ("GET", "/tenants/{id}/contract"): show,
    ("PUT", "/tenants/{id}/contract/signed"): set_signed,
    ("PUT", "/tenants/{id}/contract/clauses/{name}"): set_clause,
    ("DELETE", "/tenants/{id}/contract/clauses/{name}"): remove_clause,
}
