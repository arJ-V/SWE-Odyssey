"""What the portal's lists share (docs/api-portal.md, "Lists and pages"): `limit` (default 50, at
most 200), `since`/`until` days, and opaque cursors (base64 JSON naming the list, the account and a
position) that another list or account refuses with 400 `invalid_cursor`.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import re

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BadRequest(ValueError):
    """A query parameter the portal cannot use: answered 400 with `code` and the message."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def query(event: dict) -> dict:
    return dict(event.get("queryStringParameters") or {})


def limit(event: dict) -> int:
    text = query(event).get("limit")
    if text in (None, ""):
        return DEFAULT_LIMIT
    try:
        value = int(text)
    except ValueError:
        raise BadRequest("invalid_request", "limit is a whole number") from None
    if not 1 <= value <= MAX_LIMIT:
        raise BadRequest("invalid_request", f"limit is between 1 and {MAX_LIMIT}")
    return value


def day(event: dict, name: str) -> str | None:
    text = query(event).get(name)
    if text in (None, ""):
        return None
    if not _DAY.match(text):
        raise BadRequest("invalid_request", f"{name} is a date, YYYY-MM-DD")
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        raise BadRequest("invalid_request", f"{name} is not a date: {text}") from None
    return text


def window(event: dict) -> tuple[str | None, str | None]:
    """`since` and `until` (dates, both inclusive); until before since is refused."""
    since, until = day(event, "since"), day(event, "until")
    if since and until and until < since:
        raise BadRequest("invalid_request", "until is before since")
    return since, until


def in_window(posted_at: str, since: str | None, until: str | None) -> bool:
    on = (posted_at or "")[:10]
    return (since is None or on >= since) and (until is None or on <= until)


def make_cursor(kind: str, account_id: str, position) -> str:
    raw = json.dumps({"k": kind, "a": account_id, "p": position}, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_cursor(event: dict, kind: str, account_id: str):
    """The position a `cursor` names, or None when the request has none."""
    text = query(event).get("cursor")
    if not text:
        return None
    try:
        decoded = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise BadRequest("invalid_cursor", "the cursor is not one this API gave") from None
    if not isinstance(decoded, dict) or decoded.get("k") != kind or decoded.get("a") != account_id or "p" not in decoded:
        raise BadRequest("invalid_cursor", f"the cursor does not belong to this list of {account_id}")
    return decoded["p"]


def page(items: list[dict], size: int, kind: str, account_id: str, position_of) -> tuple[list[dict], str | None]:
    """The first `size` items and the cursor of the rest (None when nothing follows)."""
    shown = items[:size]
    if len(items) <= size or not shown:
        return shown, None
    return shown, make_cursor(kind, account_id, position_of(shown[-1]))


def currency_of(merchant: dict, account_id: str) -> str:
    """The account's currency as onboarding recorded it (the merchant's, when the account has none)."""
    for account in merchant.get("accounts") or []:
        if account.get("account_id") == account_id and account.get("currency"):
            return account["currency"]
    return merchant.get("currency", "USD")
