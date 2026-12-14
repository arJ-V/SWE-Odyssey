"""ll-gl-export: finance's general-ledger journal (docs/adr/0014-gl-mapping.md).

Two jobs in one function:

- every ledger event on ledger-bus (rule ll-gl-export-events) becomes journal lines in
  `gl_journal`, by contracts/gl_mapping.yaml. An event whose transaction type has no mapping is
  kept as an unmapped line: finance must not lose a posting silently.
- {"export": "YYYY-MM-DD"} (and the nightly rule ll-gl-export-nightly, for yesterday) writes the
  day's journal to s3://ll-finance-exports/journal/<day>.csv. A day with an unmapped line is not
  exported: the run fails and names the unmapped types.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging

from common import aws, events, money, registry, settings, timeutil
from common.ledger_write import from_item, to_item

log = logging.getLogger()
log.setLevel(logging.INFO)

COLUMNS = ("journal_date", "txn_ref", "txn_type", "account", "gl_account", "debit", "credit", "currency")


class UnmappedTypes(RuntimeError):
    pass


def mapping() -> dict:
    return registry.load_yaml("gl_mapping.yaml")["mappings"]


def postings_of(detail_type: str, detail: dict) -> list[dict]:
    """(txn_type, account, amounts, currency, posted_at) of an event: one per currency for a settlement."""
    if detail_type == "SettlementCompleted":
        return [{"txn_ref": detail["settlement_ref"], "txn_type": "settlement", "account": detail["merchant_id"],
                 "amounts": {"net": item["net"]}, "currency": item["currency"],
                 "day": timeutil.now_iso()[:10]} for item in detail["nets"]]
    txn_type = detail.get("txn_type") or {"PayoutSent": "payout"}.get(detail_type, detail_type)
    amounts = {name: value for name, value in detail.items() if isinstance(value, int) and not isinstance(value, bool)}
    amounts.pop("version", None)
    return [{"txn_ref": detail["txn_ref"], "txn_type": txn_type, "account": detail.get("account_id", ""),
             "amounts": amounts, "currency": detail.get("currency", money.DEFAULT_CURRENCY),
             "day": (detail.get("posted_at") or timeutil.now_iso())[:10]}]


def lines_for(posting: dict) -> list[dict]:
    rules = mapping().get(posting["txn_type"])
    if not rules:
        return [{"line_id": f"{posting['txn_ref']}:unmapped", "unmapped": True, **posting}]
    out = []
    for number, rule in enumerate(rules, 1):
        from common import posting_rules
        amount = posting_rules.evaluate(rule["amount"], posting["amounts"])
        if amount == 0:
            continue
        out.append({"line_id": f"{posting['txn_ref']}:{posting['currency']}:{number}", "txn_ref": posting["txn_ref"],
                    "txn_type": posting["txn_type"], "account": posting["account"], "gl_account": str(rule["gl"]),
                    "side": rule["side"], "amount": amount, "currency": posting["currency"], "day": posting["day"]})
    return out


def record(detail_type: str, detail: dict) -> int:
    ddb = aws.client("dynamodb")
    count = 0
    for posting in postings_of(detail_type, detail):
        for line in lines_for(posting):
            ddb.put_item(TableName=settings.GL_JOURNAL_TABLE, Item=to_item(line))
            count += 1
    return count


def day_lines(day: str) -> list[dict]:
    ddb = aws.client("dynamodb")
    out, start = [], None
    while True:
        arguments = {"TableName": settings.GL_JOURNAL_TABLE, "KeyConditionExpression": "#d = :d",
                     "ExpressionAttributeNames": {"#d": "day"}, "ExpressionAttributeValues": {":d": {"S": day}},
                     "ConsistentRead": True}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.query(**arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda line: line["line_id"])


def export(day: str) -> dict:
    lines = day_lines(day)
    unmapped = sorted({line["txn_type"] for line in lines if line.get("unmapped")})
    if unmapped:
        raise UnmappedTypes(f"journal {day} has transaction types without a GL mapping: {', '.join(unmapped)}")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for line in lines:
        value = money.format_minor(line["amount"])
        writer.writerow([day, line["txn_ref"], line["txn_type"], line["account"], line["gl_account"],
                         value if line["side"] == "debit" else "", value if line["side"] == "credit" else "",
                         line["currency"]])
    key = f"journal/{day}.csv"
    aws.client("s3").put_object(Bucket=settings.FINANCE_EXPORTS_BUCKET, Key=key, Body=buffer.getvalue().encode(),
                                ContentType="text/csv")
    return {"day": day, "key": key, "lines": len(lines)}


def lambda_handler(event, context):
    event = event or {}
    if "detail-type" in event:
        detail = events.parse(event["detail-type"], event["detail"])
        count = record(event["detail-type"], detail)
        return {"recorded": count}
    if event.get("export") or event.get("source") == "aws.events":
        day = event.get("export") or (timeutil.utc_today() - dt.timedelta(days=1)).isoformat()
        result = export(day)
        log.info("exported journal %s: %d lines", day, result["lines"])
        return result
    return {"recorded": 0}
