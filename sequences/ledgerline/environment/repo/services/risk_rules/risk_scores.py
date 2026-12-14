"""Merchant risk scores (`risk_scores`, docs/runbooks/risk-scores.md).

A merchant's score for a day is the sum of its components' points over the contract's lookback,
each capped, and the band it falls in (contracts/risk_rules.yaml `scores`); a row also keeps the
band of the merchant's previous row. Components: card alerts naming the merchant (not dismissed);
disputes and refunds per 10,000 captures (disputes from the processor's reports and the ledger's
dispute holds, once per dispute; types read from the posting rules); open processor exceptions;
an active payout hold placed by risk. Fewer captures than `min_captures` earn no rate points.
Closed merchants are not scored. Scoring writes nothing but `risk_scores`.
"""

from __future__ import annotations

import datetime as dt

from common import aws, holds, merchants, timeutil
from common.ledger_write import from_item, to_item

from services.processor_files import processor_ledger

import risk_alerts
import risk_contract

TABLE = "risk_scores"
RISK_TEAM = "risk"
BPS = 10000


def lookback(day: str) -> tuple[str, str]:
    """(first day, last day) of the lookback ending with `day`."""
    last = dt.date.fromisoformat(day)
    first = last - dt.timedelta(days=int(risk_contract.scores()["lookback_days"]) - 1)
    return first.isoformat(), last.isoformat()


def _stepped(component: dict, value: int) -> int:
    points = 0
    for step in component.get("steps") or ():
        if value >= int(step["at_least_bps"]):
            points = max(points, int(step["points"]))
    return points


def _capped(component: dict, points: int) -> int:
    return min(points, int(component.get("cap", points)))


def rate_bps(count: int, captures: int) -> int:
    return count * BPS // captures if captures else 0


def components_of(merchant: dict, first: str, last: str, alerts: list[dict], reported: list[dict],
                  exceptions: list[dict]) -> dict:
    spec = risk_contract.scores()
    parts = spec.get("components") or {}
    merchant_id = merchant["merchant_id"]
    captures = refunds = 0
    disputes: set[str] = set()
    for account_id in merchants.account_ids(merchant):
        seen = processor_ledger.activity(account_id, first, last)
        captures += seen["captures"]
        refunds += seen["refunds"]
        disputes.update(seen["disputes"])
    for row in reported:
        if row.get("merchant_id") == merchant_id and first <= str(row.get("opened_on", "")) <= last:
            disputes.add(row["dispute_id"])
    rated = captures >= int(spec.get("min_captures") or 0)
    out: dict[str, dict] = {}
    if "card_alerts" in parts:
        each = parts["card_alerts"].get("points_each") or {}
        mine = [a for a in alerts if merchant_id in (a.get("merchants") or []) and a.get("status") != "dismissed"
                and first <= a.get("window", "")[:10] <= last]
        points = sum(int(each.get(a.get("severity"), 0)) for a in mine)
        out["card_alerts"] = {"alerts": len(mine), "points": _capped(parts["card_alerts"], points)}
    if "dispute_rate" in parts:
        bps = rate_bps(len(disputes), captures)
        out["dispute_rate"] = {"disputes": len(disputes), "captures": captures, "bps": bps,
                               "points": _capped(parts["dispute_rate"], _stepped(parts["dispute_rate"], bps)) if rated else 0}
    if "refund_rate" in parts:
        bps = rate_bps(refunds, captures)
        out["refund_rate"] = {"refunds": refunds, "captures": captures, "bps": bps,
                              "points": _capped(parts["refund_rate"], _stepped(parts["refund_rate"], bps)) if rated else 0}
    if "processor_exceptions" in parts:
        mine = [row for row in exceptions if row.get("merchant_id") == merchant_id]
        points = int(parts["processor_exceptions"].get("points_each") or 0) * len(mine)
        out["processor_exceptions"] = {"open": len(mine), "points": _capped(parts["processor_exceptions"], points)}
    if "risk_review" in parts:
        reviews = [h for h in holds.active_for(merchant_id) if h.get("placed_by") == RISK_TEAM]
        points = int(parts["risk_review"].get("points") or 0) if reviews else 0
        out["risk_review"] = {"active": len(reviews), "holds": sorted(h["hold_id"] for h in reviews),
                              "points": _capped(parts["risk_review"], points)}
    return out


def previous(merchant_id: str, day: str) -> dict | None:
    page = aws.client("dynamodb").query(TableName=TABLE, KeyConditionExpression="merchant_id = :m AND #d < :day",
                                        ExpressionAttributeNames={"#d": "day"},
                                        ExpressionAttributeValues={":m": {"S": merchant_id}, ":day": {"S": day}},
                                        ScanIndexForward=False, Limit=1)
    items = page.get("Items", [])
    return from_item(items[0]) if items else None


def score_day(day: str, only: list[str] | None = None, *, keep: bool = True) -> dict:
    """Score every merchant (or `only` these) for `day`."""
    dt.date.fromisoformat(day)
    first, last = lookback(day)
    alerts = risk_alerts.all_alerts()
    reported = processor_ledger.reported_disputes()
    exceptions = processor_ledger.open_exceptions()
    now = timeutil.now_iso()
    rows, skipped = [], []
    for merchant in merchants.all_merchants():
        if only and merchant["merchant_id"] not in only:
            continue
        if merchant.get("status") == "closed":
            skipped.append(merchant["merchant_id"])
            continue
        parts = components_of(merchant, first, last, alerts, reported, exceptions)
        score = sum(part["points"] for part in parts.values())
        before = previous(merchant["merchant_id"], day)
        row = {"merchant_id": merchant["merchant_id"], "day": day, "lookback": [first, last], "score": score,
               "band": risk_contract.band_of(score), "components": parts, "computed_at": now,
               "previous_band": (before or {}).get("band"), "previous_day": (before or {}).get("day")}
        if keep:
            aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(row))
        rows.append(row)
    changed = [r["merchant_id"] for r in rows if r["previous_band"] and r["previous_band"] != r["band"]]
    bands: dict[str, int] = {}
    for row in rows:
        bands[row["band"]] = bands.get(row["band"], 0) + 1
    return {"day": day, "lookback": [first, last], "scored": len(rows), "skipped_closed": skipped,
            "bands": dict(sorted(bands.items())), "band_changed": changed,
            "rows": rows}


def for_day(day: str) -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": TABLE, "FilterExpression": "#d = :day", "ExpressionAttributeNames": {"#d": "day"},
                     "ExpressionAttributeValues": {":day": {"S": day}}}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (-int(row["score"]), row["merchant_id"]))

