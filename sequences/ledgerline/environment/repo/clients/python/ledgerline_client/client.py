"""LedgerAPI client with retries that keep the request's identity (clients/python/README.md).

    client = Client(base_url, merchant_id="mer-example")
    client.capture("example-main", 1250, payer_ref="card_846794034", client_ref="ord-10492")
    client.refund("cap_...", 500, client_ref="rma-2291")

Every call is one request to the ledger however often it is sent: a retry repeats the body exactly,
`client_ref` included (docs/adr/0003-idempotency.md). Pass your own `client_ref` (your order id,
your return id) so that a retry of the whole call, after your process restarted, is the same
request too; without one the client makes one up per call, which is safe for its own retries but
not across calls.
"""

from __future__ import annotations

import time
import uuid

from ledgerline_client._transport import RETRYABLE_STATUS, ApiError, Transport

__all__ = ["ApiError", "Client", "RETRYABLE_STATUS", "new_client_ref"]


def new_client_ref(prefix: str = "sdk") -> str:
    """A client reference for one call: `<prefix>-<16 hex>` (at most 80 characters in all)."""
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


class Client:
    """LedgerAPI as a merchant's integration calls it: captures and refunds."""

    def __init__(self, base_url: str, merchant_id: str, *, timeout: float = 10.0, retries: int = 3,
                 backoff: float = 0.5, opener=None, max_wait: float = 30.0, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.merchant_id = merchant_id
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._transport = Transport(self.base_url, {}, timeout=timeout, retries=retries, backoff=backoff,
                                    max_wait=max_wait, opener=opener, sleep=sleep)

    @property
    def attempts(self) -> int:
        """How many HTTP requests this client has sent (retries included)."""
        return self._transport.attempts

    def capture(self, account_id: str, amount: int, *, payer_ref: str, client_ref: str | None = None,
                processor_ref: str | None = None) -> dict:
        """POST /captures. Answers {"status": "accepted", "capture_ref": ...} once the capture is on
        its way to the ledger."""
        body = {"merchant_id": self.merchant_id, "account_id": account_id, "amount": amount, "payer_ref": payer_ref,
                "client_ref": client_ref or new_client_ref("sdk")}
        if processor_ref:
            body["processor_ref"] = processor_ref
        return self._post("/captures", body)

    def refund(self, capture_ref: str, amount: int, *, client_ref: str | None = None) -> dict:
        """POST /refunds: give back `amount` (minor units) of a captured payment. Answers
        {"status": "accepted", "refund_ref": ...}. A refund that would take the payment's refunds
        over the payment raises ApiError with code `refund_exceeds_capture` (409); a capture the
        merchant has no capture for, status 404. Use your own return or credit-note id as `client_ref`."""
        body = {"merchant_id": self.merchant_id, "client_ref": client_ref or new_client_ref("sdk-rf"),
                "capture_ref": capture_ref, "amount": amount}
        return self._post("/refunds", body)

    def _post(self, path: str, body: dict) -> dict:
        return self._transport.request("POST", path, body)
