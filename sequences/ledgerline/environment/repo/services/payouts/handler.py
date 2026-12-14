"""ll-payouts: the payout run (docs/adr/0011-payout-holds.md, docs/runbooks/payouts.md).

On schedule (services/payouts/schedules.py: rules ll-payouts-weekly and ll-payouts-daily), and on
demand:

    {"schedule": "weekly"}                               today's scheduled run, the merchants it is due for
    {}                                                   a run for today, every merchant
    {"run_id": "2026-03-09", "merchants": ["mer-example"]}   a named run, the merchants listed

For each merchant: a merchant with an active payout hold is skipped and nothing of it is paid.
Otherwise each of its merchant accounts with a positive payable balance gets a `payout` posting
request for that balance (client_ref `payout-<run id>-<account>`, so a run asked for twice pays
once), and a line in the run's payment file for its rail (bank: fixed-width; platform wallet:
XML). The rail is the one the terms name, unless it does not take the currency (services/payouts/
rails.py). Returned payouts that are ready go out again in the same files (services/payouts/resend.py).
The answer and the `payout_runs` row list what was paid, what was held and why, and what was sent again.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import uuid

import files
import rails
import resend
import schedules
from common import accounts, aws, holds, ledger_read, merchants, metrics, settings, terms, timeutil
from common.ledger_write import to_item

log = logging.getLogger()
log.setLevel(logging.INFO)

_url: list[str] = []


def _send(requests: list[dict]) -> None:
    if not _url:
        _url.append(settings.queue_url(settings.POSTING_QUEUE))
    for request in requests:
        aws.client("sqs").send_message(
            QueueUrl=_url[0], MessageBody=json.dumps(request, separators=(",", ":"), sort_keys=True),
            MessageGroupId=request["account_id"], MessageDeduplicationId=f"{request['merchant_id']}:{request['client_ref']}"[:128])


def plan(merchant: dict, run_id: str) -> tuple[list[dict], list[dict]]:
    """(payout requests, holds that stop them) for one merchant."""
    active = holds.active_for(merchant["merchant_id"])
    if active:
        return [], active
    merchant_terms = terms.lookup(merchant["merchant_id"]) or {}
    rail, _ = rails.route(merchant_terms.get("payout_rail"), merchant_terms.get("currency", "USD"))
    requests = []
    for account_id in merchants.account_ids(merchant):
        row = ledger_read.balance_row(accounts.ledger_account(account_id, "merchant_payable"))
        amount = int((row or {}).get("balance", 0))
        if amount <= 0:
            continue
        requests.append({"txn_type": "payout", "txn_ref": f"pay_{uuid.uuid4().hex[:20]}", "merchant_id": merchant["merchant_id"],
                         "account_id": account_id, "client_ref": f"payout-{run_id}-{account_id}", "amount": amount,
                         "currency": merchant_terms.get("currency", "USD"), "rail": rail, "run_id": run_id,
                         "accepted_at": timeutil.now_iso()})
    return requests, []


def lambda_handler(event, context):
    event = event or {}
    scheduled = schedules.scheduled_run(event, timeutil.utc_today()) if event.get("schedule") else None
    run_id = (scheduled or {}).get("run_id") or event.get("run_id") or timeutil.utc_today().isoformat()
    wanted = set(event.get("merchants") or [])
    paid, held, requests, again, waiting = [], [], [], [], []
    for merchant in merchants.all_merchants():
        if wanted and merchant["merchant_id"] not in wanted:
            continue
        if merchant.get("status") != "active":
            continue
        if scheduled and not schedules.due_merchant(terms.lookup(merchant["merchant_id"]), dt.date.fromisoformat(scheduled["date"])):
            continue
        planned, stopping = plan(merchant, run_id)
        if stopping:
            held.append({"merchant_id": merchant["merchant_id"], "holds": [h["hold_id"] for h in stopping]})
            continue
        requests += planned
        paid += [{"merchant_id": r["merchant_id"], "account_id": r["account_id"], "amount": r["amount"],
                  "currency": r["currency"], "rail": r["rail"], "txn_ref": r["txn_ref"]} for r in planned]
        lines, left = resend.plan(merchant, terms.lookup(merchant["merchant_id"]) or {}, run_id)
        again += lines
        waiting += left
    _send(requests)
    again = resend.claim_all(again, run_id)
    keys = files.write(run_id, requests + again)
    row = {"run_id": run_id, "started_at": timeutil.now_iso(), "paid": paid, "held": held, "files": keys,
           "resent": [resend.summary(line) for line in again], "resend_waiting": waiting}
    if scheduled:
        row["schedule"] = scheduled["schedule"]
    aws.client("dynamodb").put_item(TableName=settings.PAYOUT_RUNS_TABLE, Item=to_item(row))
    log.info("payout run %s: %d payouts, %d merchants held, %d returns sent again", run_id, len(paid), len(held), len(again))
    metrics.emit("ll-payouts", {"PayoutsSent": len(paid), "MerchantsHeld": len(held), "ReturnsResent": len(again),
                                "ReturnsWaiting": len(waiting)},
                 Schedule=scheduled["schedule"] if scheduled else "on_demand")
    return row
