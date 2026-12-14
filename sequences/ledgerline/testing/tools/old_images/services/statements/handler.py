"""ll-statements: daily statements per merchant account, as JSON and CSV objects in S3.

Invoked every minute by a schedule (statements of today and yesterday for every merchant
account) and directly for particular statements:

    {"account_id": "kestrel-main", "date": "2026-01-14"}
    {"accounts": ["kestrel-main", "harbor-main"], "dates": ["2026-01-13", "2026-01-14"]}

The answer lists the object keys of the statements that were written or already current.
"""

from __future__ import annotations

import datetime as dt
import logging

import builder
import render
import store
from common import ledger_read, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)


def merchant_accounts() -> list[str]:
    return sorted({row["account"] for row in ledger_read.balance_rows()
                   if row.get("role") == "merchant_pending" and row.get("account")})


def lambda_handler(event, context):
    event = event or {}
    if event.get("account_id"):
        accounts = [event["account_id"]]
    else:
        accounts = event.get("accounts") or merchant_accounts()
    if event.get("date"):
        dates = [event["date"]]
    elif event.get("dates"):
        dates = list(event["dates"])
    else:
        today = timeutil.utc_today()
        dates = [(today - dt.timedelta(days=1)).isoformat(), today.isoformat()]

    written = []
    for account_id in accounts:
        loaded = builder.load(account_id)
        for date in dates:
            statement = builder.build(account_id, date, loaded)
            if statement is None:
                continue
            written.append(store.put(account_id, date, "json", render.to_json(statement)))
            written.append(store.put(account_id, date, "csv", render.to_csv(statement)))
    log.info("statements: %d accounts, %d dates, %d objects", len(accounts), len(dates), len(written))
    return {"accounts": len(accounts), "dates": dates, "objects": written}
