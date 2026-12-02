"""Keys of the prices table.

A price row is (sku, sk) with sk = "<scope>#<effective_at>", scope being a region or "*".
"""

from __future__ import annotations

from common import regions

SEPARATOR = "#"


def price_sk(scope: str, effective_at) -> str:
    if not regions.is_scope(scope):
        raise ValueError(f"unknown region {scope!r}")
    return f"{scope}{SEPARATOR}{effective_at}"


def split_sk(sk: str) -> tuple[str, str]:
    """("us", "<effective_at as written in the key>")."""
    scope, _, effective_at = sk.partition(SEPARATOR)
    return scope, effective_at


def scope_prefix(scope: str) -> str:
    return f"{scope}{SEPARATOR}"
