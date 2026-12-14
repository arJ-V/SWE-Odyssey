"""ll-portal: the merchant portal's API, MerchantAPI (docs/api.md, "Merchant portal").

A merchant's dashboard calls it with the merchant's id in `X-Merchant-Id`; a merchant sees its
own merchant accounts only.

    GET /accounts/{account_id}/balance                     pending, payable and paid out
    GET /accounts/{account_id}/transactions?since=DATE     the pending account's entries, newest first
    GET /accounts/{account_id}/statements/{date}           the day's statement (JSON) and its object key
"""

from __future__ import annotations

import logging

import statements
from common import accounts, http, ledger_read, merchants

log = logging.getLogger()
log.setLevel(logging.INFO)

PAGE = 200


def _owned(event) -> tuple[str | None, dict | None]:
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    merchant_id = headers.get("x-merchant-id", "")
    account_id = (event.get("pathParameters") or {}).get("account_id", "")
    merchant = merchants.get(merchant_id) if merchant_id else None
    if merchant is None or account_id not in merchants.account_ids(merchant):
        return None, None
    return account_id, merchant


def balance(event, account_id: str, merchant: dict) -> dict:
    out = {"account_id": account_id, "merchant_id": merchant["merchant_id"], "currency": merchant.get("currency", "USD")}
    for role in ("merchant_pending", "merchant_payable", "payout_clearing"):
        row = ledger_read.balance_row(accounts.ledger_account(account_id, role)) or {}
        out[accounts.roles()[role]] = int(row.get("balance", 0))
    return out


def transactions(event, account_id: str, merchant: dict) -> dict:
    since = (event.get("queryStringParameters") or {}).get("since", "")
    lines = []
    for entry in reversed(ledger_read.entries(accounts.ledger_account(account_id, "merchant_pending"))):
        if since and entry["posted_at"] < since:
            break
        lines.append({"seq": entry["seq"], "posted_at": entry["posted_at"], "type": entry["txn_type"],
                      "txn_ref": entry["txn_ref"], "side": entry["side"], "amount": entry["amount"],
                      "payer": entry.get("payer_ref", "")})
        if len(lines) >= PAGE:
            break
    return {"account_id": account_id, "transactions": lines}


def statement(event, account_id: str, merchant: dict) -> dict | None:
    return statements.find(account_id, (event.get("pathParameters") or {}).get("date", ""))


ROUTES = {
    "/accounts/{account_id}/balance": balance,
    "/accounts/{account_id}/transactions": transactions,
    "/accounts/{account_id}/statements/{date}": statement,
}


def lambda_handler(event, context):
    route = ROUTES.get(event.get("resource"))
    if route is None or event.get("httpMethod") != "GET":
        return http.response(404, {"error": "not_found"})
    account_id, merchant = _owned(event)
    if account_id is None:
        return http.response(403, {"error": "not_your_account"})
    answer = route(event, account_id, merchant)
    if answer is None:
        return http.response(404, {"error": "not_found"})
    return http.response(200, answer)
