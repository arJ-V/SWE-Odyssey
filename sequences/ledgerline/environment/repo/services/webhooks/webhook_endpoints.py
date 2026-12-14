"""Merchants' webhook endpoints: the `webhook_endpoints` table and the endpoints' secrets.

An endpoint belongs to one merchant and receives the topics it subscribes to. `kind` says how:
`https` endpoints are called (POST) when an event happens and again on the retry schedule until
they answer 2xx; `pull` endpoints are never called, their deliveries wait until the merchant's
integration (or `ledgerctl webhooks pull`) fetches and acknowledges them.

Endpoints are registered and changed by the contract's `managed_by` teams through `ledgerctl
webhooks`; every change is kept in the row's `history` and made with a condition on its
`record_version`, so two operators changing one endpoint cannot lose either change.

Secrets live in SSM, one SecureString per endpoint (/ledgerline/webhooks/endpoints/<endpoint id>),
as JSON: `current`, and during a rotation's overlap `previous` and `previous_until`. A secret is
shown on registration, rotation and an explicit `reveal`; everything else shows a hint.
"""

from __future__ import annotations

import ipaddress
import json
import secrets as _secrets
import urllib.parse
from datetime import timedelta

from botocore.exceptions import ClientError

import webhook_signing
import webhook_topics
from common import aws, merchants, settings, timeutil
from common.ledger_write import from_item, to_item

TABLE = "webhook_endpoints"
BY_MERCHANT = "by_merchant"
SECRET_ROOT = f"{settings.PARAMETER_ROOT}/webhooks/endpoints"
KINDS = ("https", "pull")
MAX_ENDPOINTS = 16
MAX_HISTORY = 50
SYSTEM = "ll-webhooks"


class Refused(Exception):
    """An action that cannot be done; `code` is what ll-webhooks answers with."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


# --- reading ----------------------------------------------------------------------------------------------

def get(endpoint_id: str) -> dict | None:
    item = aws.client("dynamodb").get_item(TableName=TABLE, Key={"endpoint_id": {"S": endpoint_id}},
                                          ConsistentRead=True).get("Item")
    return from_item(item) if item else None


def require(endpoint_id: str) -> dict:
    row = get(endpoint_id)
    if row is None:
        raise Refused("endpoint_not_found", endpoint_id)
    return row


def _all(call, **arguments) -> list[dict]:
    out, start = [], None
    while True:
        if start:
            arguments["ExclusiveStartKey"] = start
        page = call(TableName=TABLE, **arguments)
        out += [from_item(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(out, key=lambda row: (row["merchant_id"], row.get("created_at", ""), row["endpoint_id"]))


def for_merchant(merchant_id: str) -> list[dict]:
    return _all(aws.client("dynamodb").query, IndexName=BY_MERCHANT, KeyConditionExpression="merchant_id = :m",
                ExpressionAttributeValues={":m": {"S": merchant_id}})


def all_endpoints() -> list[dict]:
    return _all(aws.client("dynamodb").scan)


def subscribed(merchant_id: str, topic: str) -> list[dict]:
    """The merchant's enabled endpoints that receive `topic`."""
    return [row for row in for_merchant(merchant_id) if row.get("status") == "enabled" and topic in (row.get("topics") or ())]


def shown(row: dict) -> dict:
    out = {key: value for key, value in row.items() if key != "history"}
    out["history_entries"] = len(row.get("history") or ())
    return out


# --- secrets ------------------------------------------------------------------------------------------------

def secret_parameter(endpoint_id: str) -> str:
    return f"{SECRET_ROOT}/{endpoint_id}"


def _stored_secrets(endpoint_id: str) -> dict:
    try:
        value = aws.client("ssm").get_parameter(Name=secret_parameter(endpoint_id), WithDecryption=True)["Parameter"]["Value"]
    except ClientError as exc:
        if aws.error_code(exc) == "ParameterNotFound":
            raise Refused("secret_missing", f"{endpoint_id} has no secret in {SECRET_ROOT}") from None
        raise
    return json.loads(value)


def _store_secrets(endpoint_id: str, stored: dict) -> None:
    aws.client("ssm").put_parameter(Name=secret_parameter(endpoint_id), Value=json.dumps(stored, sort_keys=True),
                                    Type="SecureString", Overwrite=True)


def signing_secrets(endpoint_id: str, now: str | None = None) -> list[str]:
    """The secrets that sign an attempt now: the current one, and the previous during the overlap."""
    stored = _stored_secrets(endpoint_id)
    out = [stored["current"]]
    if stored.get("previous") and (now or timeutil.now_iso()) < stored.get("previous_until", ""):
        out.append(stored["previous"])
    return out


# --- validation ---------------------------------------------------------------------------------------------

def check_url(url: str, kind: str) -> str | None:
    """The URL an endpoint of this kind may have (None for pull endpoints); Refused otherwise."""
    if kind == "pull":
        if url:
            raise Refused("invalid_request", "a pull endpoint has no URL")
        return None
    if not url or len(url) > 400:
        raise Refused("invalid_request", "an https endpoint needs a URL of at most 400 characters")
    parts, policy = urllib.parse.urlsplit(url), webhook_topics.delivery_policy()
    host = (parts.hostname or "").lower()
    development = host in [str(h).lower() for h in policy.get("development_hosts") or ()]
    schemes = policy.get("schemes") or ["https"]
    if parts.scheme not in schemes and not (parts.scheme == "http" and development):
        raise Refused("invalid_url", f"{parts.scheme or 'no'} scheme; endpoints use {', '.join(schemes)}")
    if not host or parts.username or parts.password or parts.fragment:
        raise Refused("invalid_url", "a host, and no credentials or fragment (the signature authenticates us)")
    if not development:
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if (address is not None and (address.is_private or address.is_loopback or address.is_link_local)
                or host.endswith(".internal") or host in ("localstack", "metadata")):
            raise Refused("invalid_url", "a private or internal address is not a merchant's endpoint")
    return url


def check_topics(topics: list[str] | None) -> list[str]:
    known = webhook_topics.names()
    wanted = sorted(set(topics or known))
    unknown = [name for name in wanted if name not in known]
    if unknown:
        raise Refused("unknown_topic", f"{', '.join(unknown)}; topics: {', '.join(known)}")
    return wanted


def check_operator(operator: str) -> str:
    if operator not in webhook_topics.managers():
        raise Refused("not_allowed", f"{operator or 'nobody'} may not manage webhook endpoints "
                                     f"(managed_by: {', '.join(webhook_topics.managers())})")
    return operator


# --- writing ------------------------------------------------------------------------------------------------

def _save(row: dict, previous_version: int | None) -> dict:
    if previous_version is None:
        condition = {"ConditionExpression": "attribute_not_exists(endpoint_id)"}
    else:
        condition = {"ConditionExpression": "record_version = :v", "ExpressionAttributeValues": to_item({":v": previous_version})}
    try:
        aws.client("dynamodb").put_item(TableName=TABLE, Item=to_item(row), **condition)
    except ClientError as exc:
        if aws.error_code(exc) == "ConditionalCheckFailedException":
            raise Refused("changed_meanwhile", f"{row['endpoint_id']} was changed by someone else; read it again") from None
        raise
    return row


def _changed(row: dict, action: str, operator: str, *, at: str | None = None, detail: dict | None = None,
             drop: tuple = (), **fields) -> dict:
    at = at or timeutil.now_iso()
    updated = {key: value for key, value in dict(row, **fields).items() if key not in drop}
    entry = {"at": at, "by": operator, "action": action}
    entry.update({key: value for key, value in (detail or {}).items() if value not in (None, "", [])})
    updated.update(updated_at=at, record_version=int(row.get("record_version", 0)) + 1,
                   history=(list(row.get("history") or []) + [entry])[-MAX_HISTORY:])
    return _save(updated, int(row.get("record_version", 0)) if row.get("record_version") else None)


def register(merchant_id: str, *, operator: str, kind: str = "https", url: str = "", topics: list[str] | None = None,
             description: str = "", at: str | None = None) -> tuple[dict, str]:
    """A new endpoint and its secret (shown this once to whoever registered it)."""
    check_operator(operator)
    if kind not in KINDS:
        raise Refused("invalid_request", f"kind is one of {', '.join(KINDS)}")
    merchant = merchants.get(merchant_id)
    if merchant is None:
        raise Refused("merchant_not_found", merchant_id)
    if merchant.get("status", "active") != "active":
        raise Refused("merchant_not_active", f"{merchant_id} is {merchant.get('status')}")
    if len(for_merchant(merchant_id)) >= MAX_ENDPOINTS:
        raise Refused("too_many_endpoints", f"a merchant has at most {MAX_ENDPOINTS}")
    at, checked, secret = at or timeutil.now_iso(), check_url(url, kind), webhook_signing.new_secret()
    row = {"endpoint_id": f"we_{_secrets.token_hex(8)}", "merchant_id": merchant_id, "kind": kind,
           "topics": check_topics(topics), "status": "enabled", "description": (description or "")[:200],
           "created_at": at, "created_by": operator, "consecutive_failures": 0,
           "secret_hint": webhook_signing.hint(secret)}
    if checked:
        row["url"] = checked
    _store_secrets(row["endpoint_id"], {"current": secret, "created_at": at})
    return _changed(row, "register", operator, at=at, detail={"kind": kind, "url": checked, "topics": row["topics"]}), secret


def disable(endpoint_id: str, *, operator: str, reason: str, at: str | None = None) -> dict:
    if operator != SYSTEM:
        check_operator(operator)
    if not reason:
        raise Refused("invalid_request", "say why the endpoint is disabled")
    row = require(endpoint_id)
    if row.get("status") == "disabled":
        return row
    return _changed(row, "disable", operator, at=at, detail={"reason": reason[:300]}, status="disabled",
                    disabled_reason=reason[:300])


def enable(endpoint_id: str, *, operator: str) -> dict:
    """Enable again; failures are forgotten. Deliveries that failed meanwhile stay failed (redeliver)."""
    check_operator(operator)
    row = require(endpoint_id)
    if row.get("status") == "enabled":
        return row
    return _changed(row, "enable", operator, drop=("disabled_reason", "failing_since"), status="enabled",
                    consecutive_failures=0)


def rotate(endpoint_id: str, *, operator: str, at: str | None = None) -> tuple[dict, str]:
    """A new current secret; the old one keeps signing for the contract's overlap."""
    check_operator(operator)
    row, at = require(endpoint_id), at or timeutil.now_iso()
    hours = int(webhook_topics.delivery_policy().get("rotation_overlap_hours", 24))
    until = timeutil.iso_of(timeutil.parse_iso(at) + timedelta(hours=hours))
    secret = webhook_signing.new_secret()
    _store_secrets(endpoint_id, {"current": secret, "created_at": at, "previous": _stored_secrets(endpoint_id)["current"],
                                 "previous_until": until})
    return _changed(row, "rotate", operator, at=at, detail={"previous_signs_until": until},
                    secret_hint=webhook_signing.hint(secret)), secret


def reveal(endpoint_id: str, *, operator: str) -> tuple[dict, str]:
    """The current secret, for support to pass to the merchant; the reveal is kept in the history."""
    check_operator(operator)
    row = require(endpoint_id)
    return _changed(row, "reveal", operator), _stored_secrets(endpoint_id)["current"]


def record_attempt(endpoint_id: str, ok: bool, at: str) -> dict | None:
    """Count the endpoint's failures; disable it when every attempt has failed for the contract's
    `disable_after_days`."""
    for _ in range(3):
        row = get(endpoint_id)
        if row is None or (ok and not row.get("consecutive_failures") and not row.get("failing_since")):
            return row
        if ok:
            updated = {k: v for k, v in row.items() if k != "failing_since"}
            updated["consecutive_failures"] = 0
        else:
            updated = dict(row, consecutive_failures=int(row.get("consecutive_failures", 0)) + 1,
                           failing_since=row.get("failing_since") or at)
        updated["record_version"] = int(row.get("record_version", 0)) + 1
        try:
            saved = _save(updated, int(row.get("record_version", 0)))
        except Refused:
            continue
        days = int(webhook_topics.delivery_policy().get("disable_after_days", 3))
        since = saved.get("failing_since")
        if not ok and saved.get("status") == "enabled" and since and \
                timeutil.parse_iso(at) - timeutil.parse_iso(since) >= timedelta(days=days):
            return disable(endpoint_id, operator=SYSTEM, at=at,
                           reason=f"every delivery failed for {days} days ({saved['consecutive_failures']} attempts)")
        return saved
    return get(endpoint_id)
