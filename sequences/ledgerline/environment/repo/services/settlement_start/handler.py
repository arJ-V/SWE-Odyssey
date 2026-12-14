"""ll-settlement-start: starts SettlementMachine for every merchant (the nightly schedule).

Input   {} (settle through yesterday, UTC) or {"through": "2026-01-18"}
Output  {"through", "started": [...], "already_started": [...]}

One execution per merchant and day, named settle-<merchant>-<date>; Step Functions refuses a
second execution of that name, which is what makes the schedule safe to fire twice.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os

from botocore.exceptions import ClientError

from common import aws, ledger_read, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)


def lambda_handler(event, context):
    through = (event or {}).get("through") or (timeutil.utc_today() - dt.timedelta(days=1)).isoformat()
    merchants = sorted({row["merchant_id"] for row in ledger_read.balance_rows()
                        if row.get("role") == "merchant_pending" and row.get("merchant_id")})
    started, already = [], []
    for merchant_id in merchants:
        try:
            aws.client("stepfunctions").start_execution(
                stateMachineArn=os.environ["STATE_MACHINE_ARN"], name=f"settle-{merchant_id}-{through}",
                input=json.dumps({"merchant_id": merchant_id, "through": through}))
            started.append(merchant_id)
        except ClientError as exc:
            if aws.error_code(exc) != "ExecutionAlreadyExists":
                raise
            already.append(merchant_id)
    log.info("settlement through %s: started %d, already started %d", through, len(started), len(already))
    return {"through": through, "started": started, "already_started": already}
