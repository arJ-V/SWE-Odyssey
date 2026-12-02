"""al-query: GET /events on QueryAPI (docs/runbooks/query.md).

    tenant   required
    from,to  required; timestamps or dates, `from` inclusive, `to` exclusive, at most 31 days apart
    type     optional; an event type from the taxonomy
    reveal   optional; "true" shows personal values instead of tokens and needs the tenant's admin
             key in the X-Admin-Key header
    source   optional; "legacy" reads the clear-text copy in al-legacy-raw instead of the lake
"""

import json
import zlib
from datetime import timedelta

from common import config, legacy, policy, taxonomy, tokens
from common.timeutil import date_of, days_between, format_ts, parse_ts

MAX_RANGE = timedelta(days=31)
MAX_BODY_BYTES = 1_000_000


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def read_object(key: str) -> list[dict]:
    """Stream one lake object through zlib, so that memory stays flat however large the part is."""
    stream = config.client("s3").get_object(Bucket=config.LAKE_BUCKET, Key=key)["Body"]
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    events, pending = [], b""
    for chunk in stream.iter_chunks(65536):
        pending += inflater.decompress(chunk)
        *lines, pending = pending.split(b"\n")
        events += [json.loads(text) for text in lines if text.strip()]
    pending += inflater.flush()
    events += [json.loads(text) for text in pending.split(b"\n") if text.strip()]
    return events


def read_lake(tenant: str, days: list[str]) -> list[dict]:
    s3 = config.client("s3")
    events = []
    for day in days:
        listing = s3.list_objects_v2(Bucket=config.LAKE_BUCKET, Prefix=f"dt={day}/tenant={tenant}/")
        for item in listing.get("Contents", []):
            events += read_object(item["Key"])
    return events


def revealed(tenant: str, events: list[dict]) -> list[dict]:
    wanted = [value for event in events for value in event["fields"].values() if tokens.is_token(value)]
    values = tokens.reveal_many(tenant, wanted)
    return [dict(event, fields={name: values.get(value) or value if tokens.is_token(value) else value
                                for name, value in event["fields"].items()}) for event in events]


def handle(event, context):
    params = event.get("queryStringParameters") or {}
    headers = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    tenant = params.get("tenant")
    if not tenant or not params.get("from") or not params.get("to"):
        return respond(400, {"error": "tenant, from and to are required"})
    try:
        start, end = parse_ts(params["from"]), parse_ts(params["to"])
    except ValueError:
        return respond(400, {"error": "from and to must be timestamps or dates"})
    if end <= start or end - start > MAX_RANGE:
        return respond(400, {"error": "the range must be positive and at most 31 days"})
    event_type = params.get("type")
    if event_type and taxonomy.get(event_type) is None:
        return respond(400, {"error": f"unknown event type {event_type}"})
    reveal = params.get("reveal") == "true"
    if reveal and not policy.is_tenant_admin(tenant, headers.get("x-admin-key")):
        return respond(403, {"error": "reveal needs the admin key of this tenant"})

    first, last = format_ts(start), format_ts(end)
    days = days_between(date_of(first), date_of(format_ts(end - timedelta(milliseconds=1))))
    found = legacy.read(tenant, days) if params.get("source") == "legacy" else read_lake(tenant, days)
    events = sorted((item for item in found
                     if first <= item["ts"] < last and (not event_type or item["type"] == event_type)),
                    key=lambda item: (item["ts"], item["id"]))
    if reveal:
        events = revealed(tenant, events)
    body = {"events": events, "count": len(events)}
    if len(json.dumps(body)) > MAX_BODY_BYTES:
        return respond(413, {"error": "the result is larger than 1 MB; ask for a shorter range"})
    return respond(200, body)
