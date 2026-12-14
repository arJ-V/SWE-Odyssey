"""ll-risk-feed's hourly windows, as the rules read them.

A row of `risk_signals` is one card (`signal_key`) in one hour (`window`, YYYY-MM-DDTHH, UTC):
`payments` and `amount` (minor units) counted, `merchants` (one id per payment), `expires_at`. The
table holds the feed's retention (14 days), so a run reads it whole and keeps the hours it needs.
Views show a card masked to the last four characters of its identity (`payer:****4242`).
"""

from __future__ import annotations

import datetime as dt
import re

from common import aws

import risk_contract

_HOUR = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}$")
HOUR_FORMAT = "%Y-%m-%dT%H"


def valid_hour(text) -> bool:
    if not isinstance(text, str) or not _HOUR.match(text):
        return False
    try:
        dt.datetime.strptime(text, HOUR_FORMAT)
    except ValueError:
        return False
    return True


def parse_hour(text: str) -> dt.datetime:
    if not valid_hour(text):
        raise ValueError(f"{text!r} is not an hour (YYYY-MM-DDTHH)")
    return dt.datetime.strptime(text, HOUR_FORMAT).replace(tzinfo=dt.timezone.utc)


def hour_of(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime(HOUR_FORMAT)


def hours_back(through: str, count: int) -> list[str]:
    """`count` hours ending with `through`, oldest first."""
    end = parse_hour(through)
    return [hour_of(end - dt.timedelta(hours=n)) for n in range(count - 1, -1, -1)]


def hours_between(first: str, last: str) -> int:
    """Whole hours from `first` to `last` (negative when last is earlier)."""
    delta = parse_hour(last) - parse_hour(first)
    return int(delta.total_seconds()) // 3600


def mask(subject: str) -> str:
    """'payer:card_000004242' -> 'payer:****4242'. Shorter identities show only their length."""
    prefix = risk_contract.key_prefix()
    identity = subject[len(prefix):] if prefix and subject.startswith(prefix) else subject
    shown = prefix if prefix and subject.startswith(prefix) else ""
    if len(identity) <= 4:
        return f"{shown}<{len(identity)} characters>"
    return f"{shown}****{identity[-4:]}"


def _rows(since: str, through: str) -> list[dict]:
    from common.ledger_write import from_item
    ddb = aws.client("dynamodb")
    table = risk_contract.signals().get("table") or "risk_signals"
    out, start = [], None
    while True:
        arguments = {"TableName": table, "FilterExpression": "#w >= :s AND #w <= :t",
                     "ExpressionAttributeNames": {"#w": "window"},
                     "ExpressionAttributeValues": {":s": {"S": since}, ":t": {"S": through}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


class Windows:
    """Every window from `since` through `through`, by subject and hour."""

    def __init__(self, since: str, through: str):
        self.since, self.through = since, through
        self.by_subject: dict[str, dict[str, dict]] = {}
        self.foreign: list[str] = []
        prefix = risk_contract.key_prefix()
        for row in _rows(since, through):
            key, hour = row.get("signal_key"), row.get("window")
            if not isinstance(key, str) or not valid_hour(hour):
                continue
            if prefix and not key.startswith(prefix):
                self.foreign.append(key)
                continue
            self.by_subject.setdefault(key, {})[hour] = row

    @classmethod
    def for_hours(cls, hours: list[str], day_scope: bool = True) -> "Windows":
        """The windows the rules need to evaluate `hours`: for day rules, 23 hours more before the first."""
        first = hours_back(hours[0], risk_contract.HOURS_IN_DAY)[0] if day_scope else hours[0]
        return cls(first, hours[-1])

    def subjects(self) -> list[str]:
        return sorted(self.by_subject)

    def at(self, subject: str, hour: str) -> dict | None:
        return self.by_subject.get(subject, {}).get(hour)

    def scope(self, subject: str, hour: str, scope: str) -> list[dict]:
        """The windows of one subject a rule of `scope` looks at, evaluated at `hour`."""
        if scope == "window":
            row = self.at(subject, hour)
            return [row] if row else []
        windows = self.by_subject.get(subject, {})
        return [windows[h] for h in hours_back(hour, risk_contract.HOURS_IN_DAY) if h in windows]

    def count(self) -> int:
        return sum(len(windows) for windows in self.by_subject.values())


def measure(rows: list[dict]) -> dict:
    """What the rules compare: payments, amount and distinct merchants over some windows."""
    payments = sum(int(row.get("payments") or 0) for row in rows)
    amount = sum(int(row.get("amount") or 0) for row in rows)
    per_merchant: dict[str, int] = {}
    for row in rows:
        for merchant in row.get("merchants") or []:
            per_merchant[merchant] = per_merchant.get(merchant, 0) + 1
    expiry = max((int(row.get("expires_at") or 0) for row in rows), default=0)
    return {"payments": payments, "amount": amount, "merchants": sorted(per_merchant),
            "merchant_payments": dict(sorted(per_merchant.items())),
            "windows": sorted(row["window"] for row in rows), "expires_at": expiry}


def subject_windows(subject: str) -> list[dict]:
    """Every window of one subject, oldest first (risk-rules explain)."""
    from common.ledger_write import from_item
    table = risk_contract.signals().get("table") or "risk_signals"
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": table, "KeyConditionExpression": "signal_key = :k",
                     "ExpressionAttributeValues": {":k": {"S": subject}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: row.get("window", ""))
