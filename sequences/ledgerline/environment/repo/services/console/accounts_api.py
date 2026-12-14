"""Opening and closing merchant accounts after onboarding (common/console_accounts.py has the rules).

Jobs, not API routes (common/console_jobs.py). Opening adds the account to the merchant's record
in its merchant's currency and, when sales gives one, records its time zone at
/ledgerline/accounts/<account id>/tz, as onboarding does. The ledger knows the account from its
first posting; nothing is created in the ledger here.
"""

from __future__ import annotations

import datetime as dt

import records
from audit import Invalid
from common import aws, console_accounts, console_kyc, merchants, settings, terms, timeutil


def open_account(request) -> tuple[int, dict]:
    """{"merchant_id", "account_id", "timezone"?}"""
    body = request.body
    merchant = records.load(body.get("merchant_id"))
    account_id = body.get("account_id")
    timezone = body.get("timezone") or None
    today = dt.date.fromisoformat(timeutil.now_iso()[:10])
    console_accounts.check_open(merchant, account_id, merchants.all_merchants(),
                                kyc_block=console_kyc.blocks(merchant, today), timezone=timezone,
                                operator=request.operator)
    merchant_terms = terms.lookup(merchant["merchant_id"], fresh=True)
    if merchant_terms is None:
        raise Invalid(409, "not_onboarded", f"{merchant['merchant_id']} has no terms")
    currency = merchant_terms.get("currency") or merchant.get("currency") or "USD"
    now = timeutil.now_iso()
    account = console_accounts.new_account(account_id, currency, now, request.operator)
    after = console_accounts.with_account(merchant, account)
    detail = {"account_id": account_id, "currency": currency, "timezone": timezone}
    written = records.save(request.operator, merchant, after, "account.opened", detail, now)
    if timezone:
        name = settings.timezone_parameter(account_id)
        aws.client("ssm").put_parameter(Name=name, Value=timezone, Type="String", Overwrite=True)
        settings.remember_parameter(name, timezone)
    return 201, {"merchant_id": merchant["merchant_id"], "account": account,
                 "timezone": timezone or merchant.get("timezone"),
                 "timezone_source": "account" if timezone else "merchant", "record_version": written["record_version"]}


def close_account(request) -> tuple[int, dict]:
    """{"merchant_id", "account_id", "reason", "balances": {ledger account: balance}, "observed_at"}"""
    body = request.body
    merchant = records.load(body.get("merchant_id"))
    if request.operator not in ("finance-ops",):
        raise Invalid(403, "forbidden", "finance closes merchant accounts")
    reason = str(body.get("reason") or "").strip()
    if not reason:
        raise Invalid(400, "invalid_request", "closing an account needs a reason")
    console_accounts.check_close(merchant, body.get("account_id"), body.get("balances"))
    now = timeutil.now_iso()
    after = console_accounts.with_closed(merchant, body["account_id"], now, request.operator)
    written = records.save(request.operator, merchant, after, "account.closed",
                           {"account_id": body["account_id"], "reason": reason,
                            "observed_balances": body["balances"], "observed_at": str(body.get("observed_at") or "")}, now)
    return 200, {"merchant_id": merchant["merchant_id"], "account": console_accounts.find(written, body["account_id"]),
                 "open_accounts": [a["account_id"] for a in console_accounts.open_accounts(written)]}
