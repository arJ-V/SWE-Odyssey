"""Share links: the `shares` table.

A share lets someone without an account (a partner, a client, a newsroom down the road) fetch some
of one asset's files for a while. The owner creates it in the portal and gets a token once; the
partner presents the token to the ShareAPI (services/shares). See docs/runbooks/shares.md.

One item per share, keyed by the SHA-256 of its token (`token_hash`): the table never holds a token,
so a copy of the table, a backup or a log line of an item gives nobody a working link. The owner
names a share by its `share_id` (`shr-<hex>`), which is not a credential.

| Attribute | Meaning |
|---|---|
| `token_hash` | partition key: SHA-256 (hex) of the token |
| `share_id` | the owner's name for the share |
| `tenant_id`, `asset_id` | the asset shared |
| `subject` | `tenant_id` and `asset_id` joined by `|`: partition key of the index `by-asset` (sort key `created_at`) |
| `kinds` | the kinds the share offers (`original` and rendition kinds); absent: every rendition kind the asset has when the link is used |
| `label` | the owner's note, free text |
| `created_at`, `expires_at` | epoch seconds; the table's TTL attribute is `expires_at` |
| `revoked_at` | set once when the owner revokes the share |
| `uses`, `last_used_at` | how often a file link was handed out, and when last |

The share does not copy anything of the asset: whether the asset is shown, and what files it has,
is read from the catalog every time the link is used. That is why a share stops working when its
asset is deleted and works again when it is restored, without anything here changing.

This is the one module that writes the table (ADR 0003: writes to tables belong in `common/`).
"""

from __future__ import annotations

import hashlib
import secrets

from botocore.exceptions import ClientError

from common import aws, ddb

TABLE = "shares"
BY_ASSET = "by-asset"
# Bytes of randomness in a token (its text is about 4/3 as long).
TOKEN_BYTES = 24


class Taken(Exception):
    """A share with this token already exists (a token was drawn twice)."""


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_share_id() -> str:
    return "shr-" + secrets.token_hex(8)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def subject(tenant_id: str, asset_id: str) -> str:
    return "|".join((tenant_id, asset_id))


def create(share: dict) -> dict:
    """Store a new share (`token_hash` and `share_id` set by the caller). Raises Taken when the
    token hash exists already, which only a broken random source would cause."""
    record = dict(share, subject=subject(share["tenant_id"], share["asset_id"]))
    try:
        aws.dynamodb().put_item(TableName=TABLE, Item=ddb.to_item(record),
                                ConditionExpression="attribute_not_exists(token_hash)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Taken(share["share_id"]) from exc
        raise
    return record


def get(digest: str) -> dict | None:
    """The share whose token has this hash."""
    response = aws.dynamodb().get_item(TableName=TABLE, Key={"token_hash": {"S": digest}}, ConsistentRead=True)
    return ddb.from_item(response.get("Item"))


def of_asset(tenant_id: str, asset_id: str) -> list[dict]:
    """Every share of an asset that the table still holds, oldest first (expired ones until the
    table's TTL removes them)."""
    args = dict(TableName=TABLE, IndexName=BY_ASSET, KeyConditionExpression="#s = :s",
                ExpressionAttributeNames={"#s": "subject"},
                ExpressionAttributeValues={":s": {"S": subject(tenant_id, asset_id)}})
    found: list[dict] = []
    while True:
        page = aws.dynamodb().query(**args)
        found += [ddb.from_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return sorted(found, key=lambda s: (s.get("created_at", 0), s["share_id"]))


def revoke(digest: str, at: int) -> bool:
    """Mark a share revoked. False when it was revoked already or is gone."""
    try:
        aws.dynamodb().update_item(
            TableName=TABLE, Key={"token_hash": {"S": digest}}, UpdateExpression="SET #r = :at",
            ConditionExpression="attribute_exists(token_hash) AND attribute_not_exists(#r)",
            ExpressionAttributeNames={"#r": "revoked_at"}, ExpressionAttributeValues={":at": ddb.value(at)})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def record_use(digest: str, at: int) -> None:
    """Count one file link handed out. A share revoked or removed meanwhile is left alone."""
    try:
        aws.dynamodb().update_item(
            TableName=TABLE, Key={"token_hash": {"S": digest}}, UpdateExpression="SET #l = :at ADD #u :one",
            ConditionExpression="attribute_exists(token_hash)",
            ExpressionAttributeNames={"#l": "last_used_at", "#u": "uses"},
            ExpressionAttributeValues={":at": ddb.value(at), ":one": ddb.value(1)})
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
