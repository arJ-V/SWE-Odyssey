"""Merchants: list, show, onboard (self-serve onboarding and sales both call POST /merchants)."""

from __future__ import annotations

from audit import Invalid, record_op
from common import accounts, aws, merchants, settings, terms, timeutil
from common.ledger_write import to_item


def list_merchants(request) -> tuple[int, dict]:
    return 200, {"merchants": merchants.all_merchants()}


def show(request) -> tuple[int, dict]:
    merchant = merchants.get(request.path.get("merchant_id", ""))
    if merchant is None:
        raise Invalid(404, "not_found")
    return 200, merchant


def onboard(request) -> tuple[int, dict]:
    """{"merchant_id", "name", "timezone", "channel": "sales"|"self_serve", "currency"?,
        "accounts": [{"account_id", "timezone"?}]}: the merchant record and the standard terms.
    Sales records each account's time zone; self-serve onboarding does not ask for one."""
    body = request.body
    merchant_id = body.get("merchant_id")
    if not accounts.valid_id(merchant_id) or not isinstance(body.get("name"), str) or not body.get("accounts"):
        raise Invalid(400, "invalid_request", "merchant_id, name and accounts are required")
    if merchants.get(merchant_id) is not None:
        raise Invalid(409, "merchant_exists")
    channel = body.get("channel", "sales")
    currency = body.get("currency", "USD")
    now = timeutil.now_iso()
    record = {"merchant_id": merchant_id, "name": body["name"], "status": "active",
              "timezone": body.get("timezone", settings.DEFAULT_TIMEZONE), "onboarded_at": now[:10], "channel": channel,
              "currency": currency,
              "accounts": [{"account_id": a["account_id"], "currency": currency, "opened_at": now[:10]}
                           for a in body["accounts"]]}
    for account in record["accounts"]:
        if not accounts.valid_id(account["account_id"]):
            raise Invalid(400, "invalid_request", f"bad account id {account['account_id']!r}")
    standard = dict(terms.defaults(), merchant_id=merchant_id, currency=currency, version=1, updated_by=request.operator,
                    updated_at=now, contract={"msa": body.get("msa", ""), "signed": now[:10], "clauses": {}})
    aws.client("dynamodb").transact_write_items(TransactItems=[
        {"Put": {"TableName": settings.MERCHANTS_TABLE, "Item": to_item(record),
                 "ConditionExpression": "attribute_not_exists(merchant_id)"}},
        {"Put": {"TableName": settings.TERMS_TABLE, "Item": to_item(standard)}},
        record_op(request.operator, f"terms:{merchant_id}", "terms.create", {"version": 1}),
    ])
    if channel == "sales":
        ssm = aws.client("ssm")
        for account in body["accounts"]:
            if account.get("timezone"):
                ssm.put_parameter(Name=settings.timezone_parameter(account["account_id"]), Value=account["timezone"],
                                  Type="String", Overwrite=True)
    return 201, record
