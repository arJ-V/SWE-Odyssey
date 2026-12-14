"""ll-settlement-post: the second step of SettlementMachine (docs/adr/0012-settlement.md).

Input   {"merchant_id", "through", "nets": [{"account_id", "currency", "net"}, ...]}
Output  {"status": "settled" | "already_settled", "settlement_ref", "nets": [{"currency", "net"}, ...]}

Posts the `settlement` entries of every account in `nets` in ONE ledger transaction, together
with the settlement's idempotency record (`{merchant_id}:settle-{through}`, written only if the
key is new): a merchant's settlement for a day is posted completely or not at all, and at most
once. Then publishes SettlementCompleted with the net per currency. A merchant with nothing to
settle gets no entries and an event with an empty list.

This function is a ledger writer in its own right (ADR-0005): the state machine needs to know,
within the step, whether the settlement is in the ledger.
"""

from __future__ import annotations

import hashlib
import logging

from common import accounts, events, idempotency, ledger_write, posting_rules, settings, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)


def _request(event: dict) -> dict:
    merchant_id, through = event["merchant_id"], event["through"]
    client_ref = f"settle-{through}"
    digest = hashlib.sha256(f"{merchant_id}:{client_ref}".encode()).hexdigest()[:20]
    return {"txn_type": "settlement", "txn_ref": f"set_{digest}", "merchant_id": merchant_id, "account_id": merchant_id,
            "client_ref": client_ref, "through": through, "nets": event.get("nets") or [],
            "accepted_at": timeutil.now_iso()}


def _per_currency(nets: list[dict]) -> list[dict]:
    totals: dict[str, int] = {}
    for item in nets:
        totals[item["currency"]] = totals.get(item["currency"], 0) + item["net"]
    return [{"currency": currency, "net": net} for currency, net in sorted(totals.items())]


def lambda_handler(event, context):
    request = _request(event)
    nets = [item for item in request["nets"] if item["net"] > 0]
    summary = _per_currency(nets)
    detail = {"settlement_ref": request["txn_ref"], "merchant_id": request["merchant_id"], "through": request["through"],
              "nets": summary}
    events.build("SettlementCompleted", detail)
    if not nets:
        events.publish("SettlementCompleted", detail)
        return {"status": "settled", "settlement_ref": request["txn_ref"], "nets": []}

    entries, attrs = [], {}
    for item in nets:
        legs = posting_rules.legs("settlement", {"net": item["net"]})
        for number, leg in enumerate(legs, 1):
            entries.append({
                "account_id": accounts.ledger_account(item["account_id"], leg["role"]),
                "entry_id": f"{request['txn_ref']}:{item['account_id']}:{number}",
                "txn_ref": request["txn_ref"],
                "txn_type": "settlement",
                "leg": leg["role"],
                "side": leg["side"],
                "amount": leg["amount"],
                "merchant_id": request["merchant_id"],
                "account": item["account_id"],
                "client_ref": request["client_ref"],
                "posted_at": request["accepted_at"],
            })
        for role, ledger_account in accounts.family(item["account_id"]).items():
            attrs[ledger_account] = {"merchant_id": request["merchant_id"], "account": item["account_id"], "role": role}
    header = {"Put": {"TableName": settings.TRANSACTIONS_TABLE, "Item": ledger_write.to_item({
        "txn_ref": request["txn_ref"], "txn_type": "settlement", "merchant_id": request["merchant_id"],
        "account_id": request["merchant_id"], "client_ref": request["client_ref"], "through": request["through"],
        "nets": summary, "posted_at": request["accepted_at"], "status": "posted"})}}
    key = idempotency.key_for(request)

    def record(written):
        return idempotency.guarded_put(key, request, {"status": "posted", "txn_ref": request["txn_ref"],
                                                      "entries": written, "nets": summary})
    try:
        ledger_write.post(entries, extra_ops=[("transaction", header), ("idempotency", record)], account_attrs=attrs)
    except ledger_write.TransactionRejected as exc:
        if "idempotency" not in exc.rejected:
            raise
        log.info("settlement %s was already posted", request["txn_ref"])
        return {"status": "already_settled", "settlement_ref": request["txn_ref"], "nets": summary}
    events.publish("SettlementCompleted", detail)
    log.info("settled %s through %s: %s", request["merchant_id"], request["through"], summary)
    return {"status": "settled", "settlement_ref": request["txn_ref"], "nets": summary}
