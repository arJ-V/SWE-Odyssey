"""ll-portal's entry point (deploy/components/portal.py): the list routes are served here, every other
request goes to handler.lambda_handler unchanged. Both check `X-Merchant-Id` the same way
(handler._owned). The portal reads; it never writes (ADR-0015). Routes: docs/api-portal.md.
"""

from __future__ import annotations

import logging

import handler
import portal_accounts
import portal_disputes
import portal_pages
import portal_payouts
import portal_refunds
import portal_statements
from common import http, merchants

log = logging.getLogger()
log.setLevel(logging.INFO)

ACCOUNT_ROUTES = {
    "/accounts/{account_id}/payouts": portal_payouts.payouts,
    "/accounts/{account_id}/refunds": portal_refunds.refunds,
    "/accounts/{account_id}/disputes": portal_disputes.disputes,
    "/accounts/{account_id}/statements": portal_statements.statements,
}
MERCHANT_ROUTES = {
    "/accounts": portal_accounts.accounts,
}


def _merchant(event) -> dict | None:
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    merchant_id = headers.get("x-merchant-id", "")
    return merchants.get(merchant_id) if merchant_id else None


def _answer(route, *args) -> dict:
    try:
        return http.response(200, route(*args))
    except portal_pages.BadRequest as refused:
        return http.response(400, {"error": refused.code, "detail": str(refused)})


def lambda_handler(event, context):
    resource = event.get("resource")
    if resource not in ACCOUNT_ROUTES and resource not in MERCHANT_ROUTES:
        return handler.lambda_handler(event, context)
    if event.get("httpMethod") != "GET":
        return http.response(404, {"error": "not_found"})
    if resource in MERCHANT_ROUTES:
        merchant = _merchant(event)
        if merchant is None:
            return http.response(403, {"error": "not_your_account"})
        return _answer(MERCHANT_ROUTES[resource], event, merchant)
    account_id, merchant = handler._owned(event)
    if account_id is None:
        return http.response(403, {"error": "not_your_account"})
    return _answer(ACCOUNT_ROUTES[resource], event, account_id, merchant)
