"""MerchantAPI client: what the merchant portal shows (docs/api-portal.md). Every call is a GET with
`X-Merchant-Id`, retried like LedgerAPI calls; lists come in pages (`Page`), `iter_*` walks them.
"""

from __future__ import annotations

import time

from ledgerline_client._transport import Transport
from ledgerline_client.pagination import Page, iterate

__all__ = ["PortalClient"]


class PortalClient:
    def __init__(self, base_url: str, merchant_id: str, *, timeout: float = 10.0, retries: int = 3,
                 backoff: float = 0.5, opener=None, max_wait: float = 30.0, sleep=time.sleep):
        self.merchant_id = merchant_id
        self._transport = Transport(base_url, {"X-Merchant-Id": merchant_id}, timeout=timeout, retries=retries,
                                    backoff=backoff, max_wait=max_wait, opener=opener, sleep=sleep)

    def _get(self, path: str, **query) -> dict:
        return self._transport.request("GET", path, query=query)

    # --- single answers --------------------------------------------------------------------------------
    def accounts(self) -> dict:
        return self._get("/accounts")

    def balance(self, account_id: str) -> dict:
        return self._get(f"/accounts/{account_id}/balance")

    def transactions(self, account_id: str, *, since: str | None = None) -> list[dict]:
        """The pending account's entries, newest first, at most 200 (no pages: narrow with `since`)."""
        return self._get(f"/accounts/{account_id}/transactions", since=since).get("transactions", [])

    def statement(self, account_id: str, date: str) -> dict:
        """One day's statement: {"key", "statement"}."""
        return self._get(f"/accounts/{account_id}/statements/{date}")

    # --- lists ---------------------------------------------------------------------------------------------
    def payouts(self, account_id: str, *, since: str | None = None, until: str | None = None, limit: int | None = None,
                cursor: str | None = None) -> Page:
        answer = self._get(f"/accounts/{account_id}/payouts", since=since, until=until, limit=limit, cursor=cursor)
        return Page.of(answer, "payouts")

    def refunds(self, account_id: str, *, since: str | None = None, until: str | None = None, limit: int | None = None,
                cursor: str | None = None) -> Page:
        answer = self._get(f"/accounts/{account_id}/refunds", since=since, until=until, limit=limit, cursor=cursor)
        return Page.of(answer, "refunds")

    def disputes(self, account_id: str, *, status: str | None = None, limit: int | None = None,
                 cursor: str | None = None) -> Page:
        answer = self._get(f"/accounts/{account_id}/disputes", status=status, limit=limit, cursor=cursor)
        return Page.of(answer, "disputes")

    def statements(self, account_id: str, *, since: str | None = None, until: str | None = None, limit: int | None = None,
                   cursor: str | None = None) -> Page:
        answer = self._get(f"/accounts/{account_id}/statements", since=since, until=until, limit=limit, cursor=cursor)
        return Page.of(answer, "statements")

    def iter_payouts(self, account_id: str, **query):
        return iterate(lambda cursor: self.payouts(account_id, cursor=cursor, **query))

    def iter_refunds(self, account_id: str, **query):
        return iterate(lambda cursor: self.refunds(account_id, cursor=cursor, **query))

    def iter_disputes(self, account_id: str, **query):
        return iterate(lambda cursor: self.disputes(account_id, cursor=cursor, **query))

    def iter_statements(self, account_id: str, **query):
        return iterate(lambda cursor: self.statements(account_id, cursor=cursor, **query))
