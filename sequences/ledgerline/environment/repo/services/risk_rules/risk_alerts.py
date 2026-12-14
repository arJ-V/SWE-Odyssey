"""Alerts (`risk_alerts`, docs/runbooks/risk-rules.md).

An alert is a finding of risk_evaluate.py kept for risk to decide on. Its id is the rule, a digest
of the card's key and the hour, and it is written only if new: an hour evaluated twice raises
nothing twice. Status: open; acknowledged (ack); dismissed (with the reason; reopen makes it open
again); escalated (risk stopped the merchant's payouts: the hold is placed through the console
first, then recorded here as `hold_id`; it is lifted as any hold is). Only the contract's
`alert_teams` decide, and every decision is kept in `history`.

A finding is suppressed while an open alert of the same rule and card was raised for an hour within
the rule's `suppress_hours` before it (windows' hours, never the clock's). An alert keeps the card's
signal key to read its windows again, and expires with the newest of them.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import aws, timeutil
from common.ledger_write import from_item, to_item

import risk_contract
import risk_windows

TABLE = "risk_alerts"
BY_SUBJECT = "by_subject"
MOVES = {"ack": {"open": "acknowledged"},
         "dismiss": {"open": "dismissed", "acknowledged": "dismissed"},
         "escalate": {"open": "escalated", "acknowledged": "escalated"},
         "reopen": {"dismissed": "open"}}
FUNCTION = "ll-risk-rules"


class Refused(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def get(alert_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=TABLE, Key={"alert_id": {"S": alert_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def _all(**arguments) -> list[dict]:
    ddb = aws.client("dynamodb")
    method = ddb.query if "KeyConditionExpression" in arguments else ddb.scan
    out, start = [], None
    while True:
        if start:
            arguments["ExclusiveStartKey"] = start
        page = method(TableName=TABLE, **arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row.get("window", ""), row["alert_id"]))


def for_subject(subject: str, since_hour: str) -> list[dict]:
    return _all(IndexName=BY_SUBJECT, KeyConditionExpression="subject = :s AND #w >= :h",
                ExpressionAttributeNames={"#w": "window"},
                ExpressionAttributeValues={":s": {"S": subject}, ":h": {"S": since_hour}})


def all_alerts() -> list[dict]:
    return _all()


def _suppressing(finding: dict, known: list[dict]) -> dict | None:
    for alert in known:
        if alert["rule"] == finding["rule"] and alert.get("status") == "open" and alert["alert_id"] != finding["alert_id"]:
            if 0 <= risk_windows.hours_between(alert["window"], finding["window"]) < finding["suppress_hours"]:
                return alert
    return None


def _row(finding: dict, now: str) -> dict:
    row = {name: finding[name] for name in ("alert_id", "rule", "severity", "description", "scope", "subject", "window",
                                            "met", "payments", "amount", "merchants", "merchant_payments", "windows")}
    row.update(shown=risk_windows.mask(finding["subject"]), raised_at=now, status="open",
               history=[{"at": now, "by": FUNCTION, "action": "raised", "detail": "; ".join(finding["met"])}],
               expires_at=int(finding.get("expires_at") or 0) or timeutil.epoch() + risk_contract.retention_days() * 86400)
    return row


def raise_findings(found: list[dict], *, dry_run: bool = False) -> dict:
    """Keep the findings as alerts, oldest hour first; what happened to each."""
    now = timeutil.now_iso()
    raised, kept, suppressed = [], [], []
    known: dict[str, list[dict]] = {}
    for finding in found:
        subject = finding["subject"]
        if subject not in known:
            since = risk_windows.hours_back(finding["window"], max(finding["suppress_hours"], 48))[0]
            known[subject] = for_subject(subject, since)
        if any(alert["alert_id"] == finding["alert_id"] for alert in known[subject]):
            kept.append(finding["alert_id"])
            continue
        by = _suppressing(finding, known[subject])
        if by is not None:
            suppressed.append({"finding": finding["alert_id"], "by": by["alert_id"]})
            continue
        row = _row(finding, now)
        if not dry_run:
            try:
                aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(row),
                                                ConditionExpression="attribute_not_exists(alert_id)")
            except ClientError as exc:
                if aws.error_code(exc) != "ConditionalCheckFailedException":
                    raise
                kept.append(finding["alert_id"])
                continue
        known[subject].append(row)
        raised.append(finding["alert_id"])
    return {"raised": raised, "already_raised": kept, "suppressed": suppressed}


def decide(alert_id: str, action: str, team: str, reason: str, *, hold_id: str | None = None,
           merchant_id: str | None = None, case: str | None = None) -> dict:
    """One decision on an alert, conditional on the status it was read in."""
    if action not in MOVES:
        raise Refused("invalid_request", f"action must be one of {', '.join(MOVES)}")
    if team not in risk_contract.alert_teams():
        raise Refused("forbidden", f"{team or 'nobody'} may not decide on alerts ({', '.join(risk_contract.alert_teams())} may)")
    if not isinstance(reason, str) or len(reason.strip()) < 5:
        raise Refused("invalid_request", "a decision needs a reason")
    alert = get(alert_id)
    if alert is None:
        raise Refused("not_found", f"no alert {alert_id}")
    before = alert.get("status")
    after = MOVES[action].get(before)
    if after is None:
        raise Refused("conflict", f"an alert that is {before} cannot take {action}")
    entry = {"at": timeutil.now_iso(), "by": team, "action": action, "detail": reason.strip()}
    extra = {}
    if action == "escalate":
        if not hold_id or merchant_id not in (alert.get("merchants") or []):
            raise Refused("invalid_request", "escalate records the hold placed through the console on a merchant the alert names")
        extra = {"hold_id": hold_id, "escalated_merchant": merchant_id, "case": case or ""}
        entry["detail"] += f" (hold {hold_id} on {merchant_id})"
    names = {"#s": "status", "#h": "history", **{f"#e{n}": k for n, k in enumerate(sorted(extra))}}
    values = {":before": {"S": before}, ":after": {"S": after}, ":entry": to_item({"x": [entry]})["x"],
              **{f":e{n}": {"S": extra[k]} for n, k in enumerate(sorted(extra))}}
    update = "SET #s = :after, #h = list_append(#h, :entry)" + "".join(f", #e{n} = :e{n}" for n in range(len(extra)))
    try:
        aws.client("dynamodb").update_item(TableName=TABLE, Key={"alert_id": {"S": alert_id}}, UpdateExpression=update,
                                           ConditionExpression="#s = :before", ExpressionAttributeNames=names,
                                           ExpressionAttributeValues=values)
    except ClientError as exc:
        if aws.error_code(exc) != "ConditionalCheckFailedException":
            raise
        raise Refused("conflict", f"{alert_id} changed while this decision was made; read it again") from None
    return get(alert_id)


def summary(rows: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        by_rule = out.setdefault(row.get("status", "open"), {})
        by_rule[row["rule"]] = by_rule.get(row["rule"], 0) + 1
    return out
