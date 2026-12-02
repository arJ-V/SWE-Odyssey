"""Tokens for personal values (docs/adr/0004-tokenization.md).

A personal value never enters the stream or the lake. The producer swaps it for a token,
`tok_<24 hex digits>`, and the value goes to the vault, sealed with the tenant's data key:

    token_vault item   pk = "<tenant>#<token>"
                       ct = the sealed value, field = the field it was first seen in,
                       vhash = keyed hash of the value, created_at

A running function remembers the tokens it has minted, so one value keeps one token for as long
as that execution environment lives. Another environment mints its own.
"""

from __future__ import annotations

import os
import re

from common import config, crypto
from common.timeutil import now_ts

TOKEN = re.compile(r"^tok_[0-9a-f]{24}$")

_minted: dict[tuple[str, str], str] = {}
_values: dict[tuple[str, str], str | None] = {}


def is_token(value) -> bool:
    return isinstance(value, str) and TOKEN.match(value) is not None


def _pk(tenant: str, token: str) -> dict:
    return {"pk": {"S": f"{tenant}#{token}"}}


def tokenize(tenant: str, field: str, value: str) -> str:
    """The token standing for `value` in events of `tenant`."""
    value = str(value)
    cached = _minted.get((tenant, value))
    if cached:
        return cached
    key = crypto.data_key(tenant)
    token = "tok_" + os.urandom(12).hex()
    config.client("dynamodb").put_item(
        TableName=config.VAULT_TABLE, ConditionExpression="attribute_not_exists(pk)",
        Item=dict(_pk(tenant, token), kind={"S": "token"}, ct={"S": crypto.seal(key, value)}, field={"S": field},
                  vhash={"S": crypto.value_hash(key, value)}, created_at={"S": now_ts()}))
    _minted[(tenant, value)] = token
    _values[(tenant, token)] = value
    return token


def tokenize_many(tenant: str, values: list[tuple[str, str]]) -> dict[str, str]:
    """Mint tokens for many (field, value) pairs of one tenant in bulk. Returns value -> token."""
    key = crypto.data_key(tenant)
    fresh = []
    for field, value in values:
        value = str(value)
        if (tenant, value) in _minted:
            continue
        token = "tok_" + os.urandom(12).hex()
        _minted[(tenant, value)] = token
        _values[(tenant, token)] = value
        fresh.append({"PutRequest": {"Item": dict(
            _pk(tenant, token), kind={"S": "token"}, ct={"S": crypto.seal(key, value)}, field={"S": field},
            vhash={"S": crypto.value_hash(key, value)}, created_at={"S": now_ts()})}})
    ddb = config.client("dynamodb")
    for start in range(0, len(fresh), 25):
        pending = {config.VAULT_TABLE: fresh[start:start + 25]}
        while pending:
            pending = ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or None
    return {str(value): _minted[(tenant, str(value))] for _, value in values}


def reveal(tenant: str, token: str) -> str | None:
    """The value behind one token, or None when the vault has no value for it."""
    if (tenant, token) in _values:
        return _values[(tenant, token)]
    item = config.client("dynamodb").get_item(TableName=config.VAULT_TABLE, Key=_pk(tenant, token)).get("Item")
    value = crypto.unseal(crypto.data_key(tenant), item["ct"]["S"]) if item and "ct" in item else None
    _values[(tenant, token)] = value
    return value


def reveal_many(tenant: str, tokens: list[str]) -> dict[str, str | None]:
    """Values for many tokens at once (None where the vault has none)."""
    wanted = [token for token in dict.fromkeys(tokens) if (tenant, token) not in _values]
    ddb = config.client("dynamodb")
    for start in range(0, len(wanted), 100):
        request = {config.VAULT_TABLE: {"Keys": [_pk(tenant, token) for token in wanted[start:start + 100]]}}
        found = {}
        while request:
            response = ddb.batch_get_item(RequestItems=request)
            for item in response["Responses"].get(config.VAULT_TABLE, []):
                found[item["pk"]["S"].split("#", 1)[1]] = item
            request = response.get("UnprocessedKeys") or None
        key = crypto.data_key(tenant) if found else None
        for token in wanted[start:start + 100]:
            item = found.get(token)
            _values[(tenant, token)] = crypto.unseal(key, item["ct"]["S"]) if item and "ct" in item else None
    return {token: _values.get((tenant, token)) for token in tokens}


def backup() -> int:
    """Copy every token item of the vault to the backup table. Returns how many were copied."""
    ddb = config.client("dynamodb")
    scan = {"TableName": config.VAULT_TABLE, "FilterExpression": "kind = :kind",
            "ExpressionAttributeValues": {":kind": {"S": "token"}}}
    copied = 0
    while True:
        page = ddb.scan(**scan)
        items = page["Items"]
        for start in range(0, len(items), 25):
            pending = {config.VAULT_BACKUP_TABLE: [{"PutRequest": {"Item": item}} for item in items[start:start + 25]]}
            while pending:
                pending = ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or None
        copied += len(items)
        if "LastEvaluatedKey" not in page:
            return copied
        scan["ExclusiveStartKey"] = page["LastEvaluatedKey"]
