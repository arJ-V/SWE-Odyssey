"""Processor exceptions (`processor_exceptions`, docs/runbooks/processor-exceptions.md).

Every failed check of a processor file opens one exception per kind and charge or dispute
(`<kind>:<ref>`). A later file that checks the same thing records a sighting while it still fails,
and clears an open exception once it is in order. Status: open, investigating (a team took it),
resolved, accepted (finance-ops accepts the difference), cleared (a later file found it fine).
reopen: resolved, accepted or cleared -> open. A resolved or cleared exception that fails again is
opened again; an accepted one stays accepted. `due_on` is the day it was opened plus the kind's
`due_days`; aging is asked as of a day, never the clock's.
"""

from __future__ import annotations

import datetime as dt

from botocore.exceptions import ClientError

from common import aws, timeutil
from common.ledger_write import from_item, to_item

from processor_ledger import EXCEPTIONS_TABLE, OPEN_EXCEPTIONS, scan

FUNCTION = "ll-processor-files"
FINANCE, RISK = "finance-ops", "risk"
_CHARGES, _DISPUTES = (FINANCE,), (FINANCE, RISK)
# kind: (teams, due days, what failed)
KINDS = {
    "charge_missing": (_CHARGES, 3, "a charge the processor settled has no capture"),
    "amount_differs": (_CHARGES, 3, "the processor settled another amount than we captured"),
    "fee_charge_missing": (_CHARGES, 5, "a fee for a charge we have no capture of"),
    "fee_currency_differs": (_CHARGES, 5, "the fee is in another currency than the capture"),
    "fee_lines_differ": (_CHARGES, 5, "the fee's parts do not add up to its total"),
    "dispute_charge_missing": (_DISPUTES, 2, "a dispute of a charge we have no capture of"),
    "dispute_currency_differs": (_DISPUTES, 2, "the dispute is in another currency than the capture"),
    "dispute_not_held": (_DISPUTES, 2, "the ledger holds nothing for the dispute"),
    "dispute_hold_differs": (_DISPUTES, 2, "the ledger holds another amount than the dispute's"),
    "dispute_decision_not_posted": (_DISPUTES, 2, "the dispute is decided; the ledger still holds it"),
}
ACTIONS = {"investigate": {"open": "investigating"},
           "note": {"open": "open", "investigating": "investigating"},
           "resolve": {"open": "resolved", "investigating": "resolved"},
           "accept": {"open": "accepted", "investigating": "accepted"},
           "reopen": {"resolved": "open", "accepted": "open", "cleared": "open"}}


class Refused(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def get(exception_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=EXCEPTIONS_TABLE, Key={"exception_id": {"S": exception_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def _put(row: dict, read_status: str | None) -> None:
    """Write the row if its status is still the one it was read with (None: if it is new)."""
    if read_status is None:
        extra = {"ConditionExpression": "attribute_not_exists(exception_id)"}
    else:
        extra = {"ConditionExpression": "#s = :s", "ExpressionAttributeNames": {"#s": "status"},
                 "ExpressionAttributeValues": {":s": {"S": read_status}}}
    aws.client("dynamodb").put_item(TableName=EXCEPTIONS_TABLE, Item=to_item(row), **extra)


def _due(day: str, kind: str) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=KINDS[kind][1])).isoformat()


def _event(by: str, action: str, detail: str) -> dict:
    return {"at": timeutil.now_iso(), "by": by, "action": action, "detail": detail}


def observe(kind: str, ref: str, failing: bool, facts: dict, source: str, day: str) -> str | None:
    """A check of `kind` on `ref` in file `source` of `day`: opened, seen, reopened, cleared, noted or None."""
    key = f"{kind}:{ref}"
    for _ in range(3):
        row = get(key)
        if row is None and not failing:
            return None
        if row is None:
            teams, _, description = KINDS[kind]
            row, status, outcome = {"exception_id": key, "kind": kind, "ref": ref, "description": description,
                                    "teams": list(teams), "status": "open", "opened_at": timeutil.now_iso(),
                                    "opened_on": day, "due_on": _due(day, kind), "first_file": source, "sightings": 0,
                                    "merchant_id": facts.get("merchant_id", ""),
                                    "history": [_event(FUNCTION, "opened", f"found in {source}")]}, None, "opened"
        else:
            status = row["status"]
            if not failing:
                if status not in OPEN_EXCEPTIONS:
                    return None
                outcome = "cleared"
                row.update(status="cleared", cleared_at=timeutil.now_iso())
                row["history"].append(_event(FUNCTION, "cleared", f"fine in {source}"))
            elif status in OPEN_EXCEPTIONS:
                outcome = "seen"
                if row["history"][-1]["action"] != "seen again":
                    row["history"].append(_event(FUNCTION, "seen again", f"in {source}"))
            elif status == "accepted":
                outcome = "noted"
                row["history"].append(_event(FUNCTION, "seen again", f"in {source}; accepted, left as it is"))
            else:
                outcome = "reopened"
                row.update(status="open", opened_on=day, due_on=_due(day, kind))
                row["history"].append(_event(FUNCTION, "reopened", f"was {status}; found again in {source}"))
        row.update(last_file=source, facts=facts, sightings=int(row["sightings"]) + (1 if failing else 0))
        try:
            _put(row, status)
            return outcome
        except ClientError as exc:
            if aws.error_code(exc) != "ConditionalCheckFailedException":
                raise
    raise RuntimeError(f"{key} kept changing while {source} was checked")


def act(exception_id: str, action: str, team: str, reason: str, assignee: str | None = None) -> dict:
    """One action of a team on an exception, conditional on the status it was read in."""
    if action not in ACTIONS:
        raise Refused("invalid_request", f"action must be one of {', '.join(ACTIONS)}")
    row = get(exception_id)
    if row is None:
        raise Refused("not_found", f"no exception {exception_id}")
    if team not in row["teams"] or (action == "accept" and team != FINANCE):
        allowed = FINANCE if action == "accept" else ", ".join(row["teams"])
        raise Refused("forbidden", f"{team or 'nobody'} may not {action} {row['kind']} ({allowed} may)")
    if not isinstance(reason, str) or len(reason.strip()) < 5:
        raise Refused("invalid_request", "every action needs a reason")
    if action == "investigate" and not (assignee or "").strip():
        raise Refused("invalid_request", "investigate names who is on it (assignee)")
    read_status = row["status"]
    row["status"] = ACTIONS[action].get(read_status)
    if row["status"] is None:
        raise Refused("conflict", f"an exception that is {read_status} cannot take {action}")
    detail = reason.strip()
    if action == "investigate":
        row["assignee"] = assignee.strip()
        detail += f" (assignee {row['assignee']})"
    if action in ("resolve", "accept"):
        row.update(closed_at=timeutil.now_iso(), closed_by=team)
    if action == "reopen":
        day = timeutil.now_iso()[:10]
        row.update(opened_on=day, due_on=_due(day, row["kind"]))
    row["history"].append(_event(team, action, detail))
    try:
        _put(row, read_status)
    except ClientError as exc:
        if aws.error_code(exc) != "ConditionalCheckFailedException":
            raise
        raise Refused("conflict", f"{exception_id} changed meanwhile; read it again") from None
    return row


def all_exceptions() -> list[dict]:
    return sorted(scan(EXCEPTIONS_TABLE), key=lambda row: (row.get("opened_at", ""), row["exception_id"]))


def aging(day: str, rows: list[dict] | None = None) -> dict:
    """Open and investigating exceptions as of `day`, per kind: how many, how many past due, the oldest."""
    dt.date.fromisoformat(day)
    kinds: dict[str, dict] = {}
    for row in all_exceptions() if rows is None else rows:
        if row.get("status") not in OPEN_EXCEPTIONS or row.get("opened_on", "") > day:
            continue
        bucket = kinds.setdefault(row["kind"], {"open": 0, "overdue": 0, "oldest": row["opened_on"]})
        bucket["open"] += 1
        bucket["overdue"] += 1 if row["due_on"] < day else 0
        bucket["oldest"] = min(bucket["oldest"], row["opened_on"])
    return {"day": day, "kinds": dict(sorted(kinds.items())), "open": sum(b["open"] for b in kinds.values()),
            "overdue": sum(b["overdue"] for b in kinds.values())}
