"""Shape checks for AdminAPI requests.

The console checks form, never meaning. A clause is free text (docs/adr/0009-tenant-contracts.md):
it is stored exactly as entered, so the only wording refused is wording that would not survive
being stored and read back as the same text: empty, too long, with control characters, or with
whitespace at either end that nobody would see in the console.
"""

from __future__ import annotations

import datetime
import re

from common import audit, http

TENANT_ID = re.compile(r"^t-[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
CLAUSE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
KEY_ALIAS = re.compile(r"^alias/mv-tenant-[a-z0-9][a-z0-9-]{0,40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_NAME = 80
MAX_CLAUSE = 4000
MAX_QUOTA = 1 << 50


def tenant_id(value) -> str:
    if not isinstance(value, str) or not TENANT_ID.match(value):
        raise http.ApiError(400, "bad_tenant_id", "tenant ids look like t-<name>: lower-case letters, digits, '-'")
    return value


def display_name(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_NAME or not value.isprintable():
        raise http.ApiError(400, "bad_name", f"name is 1-{MAX_NAME} printable characters")
    if value != value.strip():
        raise http.ApiError(400, "bad_name", "name may not start or end with whitespace")
    return value


def quota_bytes(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_QUOTA:
        raise http.ApiError(400, "bad_quota", "quota_bytes is a positive whole number of bytes")
    return value


def clause_name(value) -> str:
    if not isinstance(value, str) or not CLAUSE_NAME.match(value):
        raise http.ApiError(400, "bad_clause_name",
                            "clause names are short identifiers: a-z, digits and '_', starting with a letter")
    return value


def clause_text(value) -> str:
    if not isinstance(value, str) or not value:
        raise http.ApiError(400, "bad_clause_text", "the clause's wording is required")
    if len(value) > MAX_CLAUSE:
        raise http.ApiError(400, "bad_clause_text", f"a clause is at most {MAX_CLAUSE} characters")
    if any(not ch.isprintable() for ch in value):
        raise http.ApiError(400, "bad_clause_text", "a clause is one paragraph of printable text")
    if value != value.strip():
        raise http.ApiError(400, "bad_clause_text",
                            "a clause may not start or end with whitespace (it is stored exactly as sent)")
    return value


def signed_date(value) -> str:
    if not isinstance(value, str):
        raise http.ApiError(400, "bad_date", "signed is a date, YYYY-MM-DD")
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise http.ApiError(400, "bad_date", "signed is a date, YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise http.ApiError(400, "bad_date", "signed is a date, YYYY-MM-DD")
    return value


def key_alias(value) -> str:
    if not isinstance(value, str) or not KEY_ALIAS.match(value):
        raise http.ApiError(400, "bad_alias", "a tenant's key alias looks like alias/mv-tenant-<name> "
                                              "(docs/adr/0010-tenant-keys.md)")
    return value


def digest(value) -> str:
    if not isinstance(value, str) or not SHA256.match(value):
        raise http.ApiError(400, "bad_sha256", "sha256 is 64 lower-case hex digits")
    return value


def expected(body: dict, current):
    """What the caller says the attribute held when it decided on the change.

    `expect` absent from the body: the caller did not say, and the value just read stands.
    `expect: null`: the caller saw nothing there. Anything else: the value the caller saw."""
    if "expect" not in body:
        return current
    value = body["expect"]
    return audit.ABSENT if value is None else value


def limit(event: dict, default: int = 50, ceiling: int = 500) -> int:
    raw = (event.get("queryStringParameters") or {}).get("limit")
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise http.ApiError(400, "bad_limit", "limit is a whole number") from exc
    if not 1 <= value <= ceiling:
        raise http.ApiError(400, "bad_limit", f"limit is between 1 and {ceiling}")
    return value


def query(event: dict, name: str) -> str | None:
    value = (event.get("queryStringParameters") or {}).get(name)
    return value if value else None
