#!/usr/bin/env python3
"""Load the sample history in seed/ into the ledger.

    python3 tools/seed.py            load every seed file that has not been loaded yet

Each seed/*.csv file holds posting requests (one capture per row, with the time it was
accepted). They are sent to ledger.fifo and posted by ll-poster like any other request, so the
sample data obeys the same rules as live data. When a file's requests have all been posted, the
statements of its accounts and days are built and the file is marked as loaded in SSM
(/ledgerline/seed/<file name>); a loaded file is never sent again.

The seed component runs this on every deploy.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws, settings

WAIT_SECONDS = 600


def _marker(path: Path) -> str:
    return f"{settings.PARAMETER_ROOT}/seed/{path.stem}"


def _requests(path: Path) -> list[dict]:
    """The file's rows as posting requests, the accounts taking turns: each account keeps its own
    order (which is all the ledger cares about), and a batch on the queue holds many accounts, which
    the poster works on side by side."""
    with open(path, newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_account: dict[str, list[dict]] = {}
    for row in rows:
        by_account.setdefault(row["account_id"], []).append(row)
    rows = [queue[turn] for turn in range(max(map(len, by_account.values()), default=0))
            for queue in by_account.values() if turn < len(queue)]
    return [{
        "txn_type": "capture",
        "txn_ref": row["txn_ref"],
        "merchant_id": row["merchant_id"],
        "account_id": row["account_id"],
        "client_ref": row["client_ref"],
        "amount": int(row["amount"]),
        "payer_ref": row["payer_ref"],
        "accepted_at": row["accepted_at"],
    } for row in rows]


def _send(requests: list[dict]) -> None:
    sqs = aws.client("sqs")
    url = settings.queue_url(settings.POSTING_QUEUE)
    for start in range(0, len(requests), 10):
        batch = requests[start:start + 10]
        answer = sqs.send_message_batch(QueueUrl=url, Entries=[{
            "Id": str(index),
            "MessageBody": json.dumps(request, separators=(",", ":"), sort_keys=True),
            "MessageGroupId": request["account_id"],
            "MessageDeduplicationId": f"seed-{request['txn_ref']}",
        } for index, request in enumerate(batch)])
        if answer.get("Failed"):
            raise RuntimeError(f"could not send seed requests: {answer['Failed']}")


def _wait_posted(requests: list[dict]) -> None:
    """Requests of one account are posted in order, so the last one of each account is enough to watch."""
    last = {request["account_id"]: request["txn_ref"] for request in requests}
    ddb = aws.client("dynamodb")
    deadline = time.monotonic() + WAIT_SECONDS
    pending = set(last.values())
    while pending:
        found = ddb.batch_get_item(RequestItems={settings.TRANSACTIONS_TABLE: {
            "Keys": [{"txn_ref": {"S": ref}} for ref in sorted(pending)], "ProjectionExpression": "txn_ref"}})
        pending -= {item["txn_ref"]["S"] for item in found["Responses"].get(settings.TRANSACTIONS_TABLE, [])}
        if pending and time.monotonic() > deadline:
            raise RuntimeError(f"seed requests not posted after {WAIT_SECONDS}s: {sorted(pending)[:5]}")
        if pending:
            time.sleep(1)


def _build_statements(requests: list[dict]) -> int:
    accounts = sorted({request["account_id"] for request in requests})
    dates = sorted({request["accepted_at"][:10] for request in requests})
    answer = aws.client("lambda").invoke(FunctionName="ll-statements",
                                         Payload=json.dumps({"accounts": accounts, "dates": dates}).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    if answer.get("FunctionError"):
        raise RuntimeError(f"ll-statements failed: {body}")
    return len(body.get("objects", []))


def load(repo: Path, log=print) -> str:
    loaded, skipped = [], []
    for path in sorted((repo / "seed").glob("*.csv")):
        if settings.parameter(_marker(path)):
            skipped.append(path.name)
            continue
        requests = _requests(path)
        started = time.monotonic()
        _send(requests)
        _wait_posted(requests)
        objects = _build_statements(requests)
        aws.client("ssm").put_parameter(Name=_marker(path), Value=f"{len(requests)} requests", Type="String", Overwrite=True)
        log(f"seed file {path.name}: {len(requests)} requests posted, {objects} statement objects "
            f"({time.monotonic() - started:.1f}s)")
        loaded.append(path.name)
    return f"loaded {loaded or 'nothing new'}, already loaded {skipped or 'none'}"


if __name__ == "__main__":
    print(load(Path(__file__).resolve().parents[1]))
    sys.exit(0)
