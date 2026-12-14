"""ll-risk-feed: card velocity for risk (docs/adr/0016-risk-feed.md).

Rule ll-risk-feed-captures sends every EntryPosted of a capture here. For the payer of each
payment it counts payments and their amount per hour in `risk_signals` (key `payer:<payer>`,
window `YYYY-MM-DDTHH`). Risk's rules read the windows: many payments of one card across
merchants in a short time is the pattern it watches for.
"""

from __future__ import annotations

import logging

from common import aws, events, settings, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)

RETENTION_SECONDS = 14 * 86400


def signal_key(detail: dict) -> str | None:
    payer = detail.get("payer_ref")
    return f"payer:{payer}" if payer else None


def lambda_handler(event, context):
    detail = events.parse(event["detail-type"], event["detail"])
    if detail.get("txn_type") != "capture":
        return {"counted": 0}
    key = signal_key(detail)
    if key is None:
        return {"counted": 0}
    window = (detail.get("posted_at") or timeutil.now_iso())[:13]
    aws.client("dynamodb").update_item(
        TableName=settings.RISK_SIGNALS_TABLE, Key={"signal_key": {"S": key}, "window": {"S": window}},
        UpdateExpression="ADD payments :one, amount :amount SET merchants = list_append(if_not_exists(merchants, :empty), :m), "
                         "expires_at = :exp",
        ExpressionAttributeValues={":one": {"N": "1"}, ":amount": {"N": str(detail["amount"])},
                                   ":m": {"L": [{"S": detail["merchant_id"]}]}, ":empty": {"L": []},
                                   ":exp": {"N": str(timeutil.epoch() + RETENTION_SECONDS)}})
    return {"counted": 1, "key": key, "window": window}
