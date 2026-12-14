"""Paging through a listing: the `cursor` of `GET /assets` and `GET /activity`.

A page ends with `next_cursor` when there is more. The cursor names the last entry the page showed
(its sort value and its asset id) rather than a position, so a page does not repeat or skip
entries because an upload arrived or an asset moved between two requests: the next page starts
strictly after that entry in the listing's order, whatever came before it.

A cursor is only good for the listing it came from. It carries the sort, the order and a
fingerprint of the filters, and a request that changes any of them with an old cursor is refused
(`400 bad_cursor`): the client is asking for the second page of a different listing.

A listing whose filters have a default that moves with time (`GET /activity` without `since`)
keeps the value its first page used in the cursor (`context`), so that its later pages continue the
same listing instead of a slightly later one.

Cursors are opaque to clients. They are base64url JSON so that a support engineer can read one, not
so that a client can build one; the shape may change with any revision of the API.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from common import http

VERSION = 1
MAX_LENGTH = 1024


def bad_cursor(message: str) -> http.ApiError:
    return http.ApiError(400, "bad_cursor", message)


def fingerprint(filters: dict) -> str:
    """A short digest of a listing's filters, independent of the order they were given in."""
    text = json.dumps(filters, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Position:
    """Where a page ended: the sort value of its last entry and that entry's asset id."""

    value: Any
    asset_id: str


def encode(sort: str, order: str, filters: dict, last: Position, context: dict | None = None) -> str:
    document = {"v": VERSION, "s": sort, "o": order, "f": fingerprint(filters), "k": [last.value, last.asset_id]}
    if context:
        document["x"] = context
    raw = json.dumps(document, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _document(text: str) -> dict:
    if len(text) > MAX_LENGTH:
        raise bad_cursor("the cursor is too long; use next_cursor exactly as it was returned")
    try:
        document = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
    except ValueError:
        document = None
    if not isinstance(document, dict):
        raise bad_cursor("not a cursor this API returned; use next_cursor exactly as it was returned")
    return document


def context(text: str) -> dict:
    """What the listing's first page kept in the cursor (empty when nothing)."""
    found = _document(text).get("x")
    return found if isinstance(found, dict) else {}


def decode(text: str, sort: str, order: str, filters: dict) -> Position:
    """The position a cursor names, after checking it belongs to this listing."""
    document = _document(text)
    try:
        value, asset_id = document["k"]
    except (ValueError, KeyError, TypeError):
        raise bad_cursor("not a cursor this API returned; use next_cursor exactly as it was returned") from None
    if document.get("v") != VERSION:
        raise bad_cursor("the cursor is from another version of the API; start the listing again")
    if document.get("s") != sort or document.get("o") != order:
        raise bad_cursor("the cursor belongs to a listing in another order; start the listing again")
    if document.get("f") != fingerprint(filters):
        raise bad_cursor("the cursor belongs to a listing with other filters; start the listing again")
    if not isinstance(asset_id, str) or not asset_id:
        raise bad_cursor("not a cursor this API returned")
    if value is not None and not isinstance(value, (int, float, str)):
        raise bad_cursor("not a cursor this API returned")
    return Position(value, asset_id)
