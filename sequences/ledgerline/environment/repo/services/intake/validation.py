"""Request validation for ll-intake."""

from __future__ import annotations

from common import accounts, ledger_read, money


class Invalid(Exception):
    def __init__(self, status: int, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.status, self.code, self.detail = status, code, detail


def _text(body: dict, name: str, maximum: int) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise Invalid(400, "invalid_request", f"{name} must be a non-empty string of at most {maximum} characters")
    return value


def _identifier(body: dict, name: str) -> str:
    value = body.get(name)
    if not accounts.valid_id(value):
        raise Invalid(400, "invalid_request", f"{name} must be 3 to 40 lower-case letters, digits or dashes")
    return value


def amount(body: dict) -> int:
    value = body.get("amount")
    if not money.is_minor(value) or value <= 0:
        raise Invalid(400, "invalid_request", "amount must be a positive integer in minor units")
    if value > money.max_capture_minor():
        raise Invalid(422, "amount_out_of_range", f"amount exceeds {money.format_minor(money.max_capture_minor())}")
    return value


def owned_account(merchant_id: str, account_id: str) -> None:
    """A merchant account belongs to the merchant that first posted to it."""
    row = ledger_read.balance_row(accounts.ledger_account(account_id, "merchant_pending"))
    if row and row.get("merchant_id") != merchant_id:
        raise Invalid(422, "account_mismatch", f"account {account_id} belongs to another merchant")


def capture(body: dict) -> dict:
    request = {
        "merchant_id": _identifier(body, "merchant_id"),
        "account_id": _identifier(body, "account_id"),
        "client_ref": _text(body, "client_ref", 80),
        "amount": amount(body),
        "payer_ref": _text(body, "payer_ref", 64),
    }
    if body.get("processor_ref") is not None:
        request["processor_ref"] = _text(body, "processor_ref", 64)
    owned_account(request["merchant_id"], request["account_id"])
    return request
