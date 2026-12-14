"""ll-capture-sync: POST /capture-sync, the back office's capture path.

tools/backoffice_capture.py uses it for captures taken by phone or corrected by hand: it posts
the capture before it answers, so the caller sees the entries at once. The back office's own case
number is kept as `reference` on the transaction; `source` says where the capture came from.
"""

from __future__ import annotations

import logging
import uuid

from common import accounts, events, fees, http, ledger_write, money, posting_rules, settings, terms, timeutil

log = logging.getLogger()
log.setLevel(logging.INFO)


def lambda_handler(event, context):
    try:
        body = http.json_body(event)
    except ValueError as exc:
        return http.response(400, {"error": "invalid_request", "detail": str(exc)})
    merchant_id, account_id = body.get("merchant_id"), body.get("account_id")
    gross, payer_ref, reference = body.get("amount"), body.get("payer_ref"), body.get("reference")
    if not (accounts.valid_id(merchant_id) and accounts.valid_id(account_id) and money.is_minor(gross) and gross > 0
            and isinstance(payer_ref, str) and payer_ref and isinstance(reference, str) and reference):
        return http.response(400, {"error": "invalid_request",
                                   "detail": "merchant_id, account_id, amount, payer_ref and reference are required"})
    merchant_terms = terms.lookup(merchant_id)
    if merchant_terms is None:
        return http.response(422, {"error": "merchant_not_onboarded"})

    capture_ref = f"cap_{uuid.uuid4().hex[:20]}"
    client_ref = f"bo-{uuid.uuid4().hex[:24]}"
    posted_at = timeutil.now_iso()
    fee = fees.fee_for(gross, merchant_terms)
    entries = []
    for number, leg in enumerate(posting_rules.legs("capture", {"gross": gross, "fee": fee}), 1):
        entries.append({
            "account_id": accounts.ledger_account(account_id, leg["role"]),
            "entry_id": f"{capture_ref}:{number}",
            "txn_ref": capture_ref,
            "txn_type": "capture",
            "leg": leg["role"],
            "side": leg["side"],
            "amount": leg["amount"],
            "merchant_id": merchant_id,
            "account": account_id,
            "client_ref": client_ref,
            "posted_at": posted_at,
            "payer_ref": payer_ref,
        })
    header = {"Put": {"TableName": settings.TRANSACTIONS_TABLE, "Item": ledger_write.to_item({
        "txn_ref": capture_ref, "txn_type": "capture", "merchant_id": merchant_id, "account_id": account_id,
        "client_ref": client_ref, "amount": gross, "fee": fee, "posted_at": posted_at, "status": "posted",
        "source": "backoffice", "reference": reference})}}
    attrs = {ledger_account: {"merchant_id": merchant_id, "account": account_id, "role": role}
             for role, ledger_account in accounts.family(account_id).items()}
    written = ledger_write.post(entries, extra_ops=[("transaction", header)], account_attrs=attrs)
    events.publish("EntryPosted", {
        "txn_ref": capture_ref, "txn_type": "capture", "merchant_id": merchant_id, "account_id": account_id,
        "client_ref": client_ref, "amount": gross, "fee": fee, "payer_ref": payer_ref, "posted_at": posted_at})
    log.info("posted %s synchronously (%d entries)", capture_ref, len(written))
    return http.response(200, {"status": "posted", "capture_ref": capture_ref, "reference": reference,
                               "entries": len(written)})
