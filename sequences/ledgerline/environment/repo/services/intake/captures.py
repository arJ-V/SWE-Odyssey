"""POST /captures."""

from __future__ import annotations

import queueing
import validation
from common import http, timeutil


def create(body: dict, raw: str) -> dict:
    request = validation.capture(body)
    capture_ref = queueing.new_ref("cap")
    posting = {
        "txn_type": "capture",
        "txn_ref": capture_ref,
        "merchant_id": request["merchant_id"],
        "account_id": request["account_id"],
        "client_ref": request["client_ref"],
        "amount": request["amount"],
        "payer_ref": request["payer_ref"],
        "accepted_at": timeutil.now_iso(),
    }
    if request.get("processor_ref"):
        posting["processor_ref"] = request["processor_ref"]
    queueing.enqueue(posting, raw)
    return http.response(202, {"status": "accepted", "capture_ref": capture_ref})
