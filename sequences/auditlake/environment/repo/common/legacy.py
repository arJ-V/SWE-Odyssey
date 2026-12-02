"""The legacy clear-text copy (docs/runbooks/legacy-bucket.md).

Before tokenization existed, consumers read audit events from `al-legacy-raw` with personal values
in clear. Until they have moved to the query API the collector keeps that bucket supplied: every
part it writes is copied there, under the same part number, with tokens resolved back to values.
"""

from __future__ import annotations

import gzip
import json

from common import codec, config, tokens


def object_key(tenant: str, dt: str, number: int) -> str:
    return f"dt={dt}/tenant={tenant}/part-{number:05d}.jsonl.gz"


def in_clear(event: dict) -> dict:
    fields = {}
    for name, value in event["fields"].items():
        if tokens.is_token(value):
            value = tokens.reveal(event["tenant"], value) or value
        fields[name] = value
    return dict(event, fields=fields)


def copy(tenant: str, dt: str, number: int, events: list[dict]) -> str:
    key = object_key(tenant, dt, number)
    lines = b"".join(codec.line(in_clear(event)) for event in codec.order(events))
    config.client("s3").put_object(Bucket=config.LEGACY_BUCKET, Key=key, Body=gzip.compress(lines, mtime=0))
    return key


def read(tenant: str, days: list[str]) -> list[dict]:
    """Every event of the tenant stored in the legacy bucket for the given dates."""
    s3 = config.client("s3")
    events = []
    for day in days:
        request = {"Bucket": config.LEGACY_BUCKET, "Prefix": f"dt={day}/tenant={tenant}/"}
        while True:
            page = s3.list_objects_v2(**request)
            for item in page.get("Contents", []):
                body = s3.get_object(Bucket=config.LEGACY_BUCKET, Key=item["Key"])["Body"].read()
                events += [json.loads(text) for text in gzip.decompress(body).splitlines() if text.strip()]
            if not page.get("IsTruncated"):
                break
            request["ContinuationToken"] = page["NextContinuationToken"]
    return events
