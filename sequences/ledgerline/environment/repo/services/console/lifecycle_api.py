"""Merchant status changes: suspend, reinstate, close (common/console_lifecycle.py has the rules).

Jobs, not API routes (common/console_jobs.py). Each change is audited under `merchant:<id>` with
the status before and after, the reason and the case. Closing a merchant records the balances
the caller observed just before asking (the console has no access to the ledger; bin/ledgerctl
reads them and the console checks that they cover every ledger account of the merchant's money
and are all zero).
"""

from __future__ import annotations

import datetime as dt

import records
from audit import Invalid
from common import console_kyc, console_lifecycle, holds, timeutil


def _case(body: dict) -> str | None:
    case = body.get("case")
    return str(case).strip() if case not in (None, "") else None


def suspend(request) -> tuple[int, dict]:
    """{"merchant_id", "reason", "case"?}"""
    merchant = records.load(request.body.get("merchant_id"))
    console_lifecycle.check_change(merchant, "suspend", request.operator)
    reason = console_lifecycle.check_reason(request.body.get("reason"))
    now = timeutil.now_iso()
    after = console_lifecycle.apply_change(merchant, "suspend", request.operator, now, reason, _case(request.body))
    written = records.save(request.operator, merchant, after, "merchant.suspended",
                           {"from": console_lifecycle.status_of(merchant), "to": after["status"], "reason": reason,
                            **({"case": _case(request.body)} if _case(request.body) else {})}, now)
    return 200, written


def reinstate(request) -> tuple[int, dict]:
    """{"merchant_id", "reason"}: the team that suspended the merchant ends the suspension. A merchant
    whose KYC review is rejected or expired stays suspended until it is verified again. Payout holds
    are separate: an active hold still stops payouts after the reinstatement."""
    merchant = records.load(request.body.get("merchant_id"))
    console_lifecycle.check_change(merchant, "reinstate", request.operator)
    reason = console_lifecycle.check_reason(request.body.get("reason"))
    block = console_kyc.blocks(merchant, dt.date.fromisoformat(timeutil.now_iso()[:10]))
    if block:
        raise Invalid(409, "kyc_blocks", f"{merchant['merchant_id']} cannot be reinstated: {block}")
    now = timeutil.now_iso()
    after = console_lifecycle.apply_change(merchant, "reinstate", request.operator, now, reason)
    written = records.save(request.operator, merchant, after, "merchant.reinstated",
                           {"from": console_lifecycle.SUSPENDED, "to": console_lifecycle.ACTIVE, "reason": reason}, now)
    still_held = [hold["hold_id"] for hold in holds.active_for(merchant["merchant_id"])]
    return 200, dict(written, active_holds=still_held)


def close(request) -> tuple[int, dict]:
    """{"merchant_id", "reason", "balances": {ledger account: balance}, "observed_at"}"""
    merchant = records.load(request.body.get("merchant_id"))
    console_lifecycle.check_change(merchant, "close", request.operator)
    reason = console_lifecycle.check_reason(request.body.get("reason"))
    observed = request.body.get("balances")
    console_lifecycle.check_closure(merchant, observed)
    now = timeutil.now_iso()
    after = console_lifecycle.apply_change(merchant, "close", request.operator, now, reason, _case(request.body))
    written = records.save(request.operator, merchant, after, "merchant.closed",
                           {"from": console_lifecycle.status_of(merchant), "to": console_lifecycle.CLOSED,
                            "reason": reason, "observed_balances": observed,
                            "observed_at": str(request.body.get("observed_at") or "")}, now)
    return 200, written

