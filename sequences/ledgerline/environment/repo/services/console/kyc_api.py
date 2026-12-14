"""A merchant's KYC review as the console records it (common/console_kyc.py has the states and rules).

Jobs, not API routes (common/console_jobs.py). The console records where the review is and what
was received; the documents themselves live in the onboarding team's document store, not here.
"""

from __future__ import annotations

import datetime as dt

import records
from audit import Invalid
from common import console_kyc, timeutil


def move(request) -> tuple[int, dict]:
    """{"merchant_id", "to", "note"?, "documents"? (with to=submitted)}"""
    body = request.body
    merchant = records.load(body.get("merchant_id"))
    to = body.get("to")
    if to not in console_kyc.STORED_STATES:
        raise Invalid(400, "invalid_request", f"to is one of {', '.join(console_kyc.STORED_STATES)}")
    console_kyc.check_transition(merchant, to, request.operator)
    documents = None
    if to == console_kyc.SUBMITTED:
        documents = console_kyc.check_documents(body.get("documents"), merchant.get("channel", "self_serve"))
    elif body.get("documents"):
        raise Invalid(400, "invalid_request", "documents are recorded when the merchant submits them")
    note = str(body.get("note") or "").strip()
    if to in (console_kyc.REJECTED, console_kyc.REQUESTED) and console_kyc.stored_state(merchant) and not note:
        raise Invalid(400, "invalid_request", f"say why the review goes back to {to}: the merchant is told")
    now = timeutil.now_iso()
    kyc = console_kyc.apply_transition(merchant, to, request.operator, now, note, documents)
    detail = {"from": console_kyc.stored_state(merchant), "to": to}
    if note:
        detail["note"] = note
    if documents:
        detail["documents"] = sorted(d["kind"] for d in documents)
    if kyc.get("expires_on") and to == console_kyc.VERIFIED:
        detail["expires_on"] = kyc["expires_on"]
    written = records.save(request.operator, merchant, dict(merchant, kyc=kyc), f"kyc.{to}", detail, now)
    return 200, {"merchant_id": merchant["merchant_id"], "kyc": written["kyc"],
                 "state": console_kyc.effective_state(written, dt.date.fromisoformat(now[:10]))}
