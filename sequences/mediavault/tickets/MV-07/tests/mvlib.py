"""Helpers shared by the mediavault graders (a copy sits beside each ticket's tests).

Everything here acts as a client of the system or as the grader-only identity: it calls the two
REST APIs, PUTs bytes to the presigned URLs the system hands out, and reads (never trusts) the
catalog and the buckets with the verifier key. Nothing imports the repository's code.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import struct
import sys
import time
import uuid
from decimal import Decimal
from urllib.parse import parse_qs, quote_plus, urlsplit

import boto3
import pytest
import requests
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). ag.repo_copy() makes
# its copies in /tmp/atlas-copy-*, which the next step's setup does not scrub, and ag.run_tool() never
# removes the copy it makes: in a chain the next step's agent would find this step's graded tree there,
# with every probe and fixture a check wrote into a copy. Each copy moves under /tmp/odyssey-grade-*,
# which setup removes before the agent's turn. ag.run_tool() and ag.run_repo() look repo_copy up in ag
# when they run, so their copies move too. Drop this once the platform's repo_copy uses that prefix.
def _grade_repo_copy(source=None):
    copy = _platform_repo_copy(source)
    moved = copy.parent.with_name("odyssey-grade-" + copy.parent.name)
    copy.parent.rename(moved)
    return moved / copy.name


if not getattr(ag.repo_copy, "odyssey_grade", False):
    _platform_repo_copy = ag.repo_copy
    _grade_repo_copy.odyssey_grade = True
    ag.repo_copy = _grade_repo_copy

TOOL = "mvctl"
SHARED = ("common", "profiles")
INGEST, RENDITIONS, LEGACY_THUMBS = "mv-ingest", "mv-renditions", "mv-legacy-thumbs"
ASSETS, TENANTS, CONTENT_INDEX = "assets", "tenants", "content_index"
QUEUE, DLQ = "ingest-queue", "ingest-dlq"
MACHINE_ARN = f"arn:aws:states:{ag.REGION}:000000000000:stateMachine:RenditionMachine"
SETTLED = ("ready", "partial", "failed")
# Seconds an upload may take from the PUT to its final state before a check gives up. The system
# does it in a few seconds; the allowance is for a host that is running many environments at once.
PIPELINE = 240
LINKING = 120
PART = 5 * 1024 * 1024
UNUSUAL_NAME = "Q3 report + final (v2) – résumé.mov"

_clients: dict = {}
_urls: dict = {}
_deserialize, _serialize = TypeDeserializer().deserialize, TypeSerializer().serialize


# --- production (generated with the image; the grader's copy is production.json beside the tests) ---

@functools.lru_cache(maxsize=1)
def facts() -> dict:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "production.json")) as handle:
        return json.load(handle)


# --- media as clients make it: a container header, then the payload (common/container.py) -------------

def header(media_type: str, duration_ms: int = 21_000, width: int = 1280, height: int = 720) -> bytes:
    code = {"video": b"v", "image": b"i", "audio": b"a"}[media_type]
    return struct.pack(">4sc I H H 3x", b"MVS1", code, duration_ms if media_type != "image" else 0,
                       width if media_type != "audio" else 0, height if media_type != "audio" else 0)


def media(content_type: str, size: int, duration_ms: int = 21_000, payload: bytes | None = None) -> bytes:
    """`size` bytes of a file of this content type as a client uploads it: header, then payload."""
    top = header(content_type.split("/")[0], duration_ms)
    body = payload if payload is not None else os.urandom(max(0, size - len(top)))
    return top + body


def verifier(service: str):
    if service not in _clients:
        _clients[service] = ag.client(service, verifier=True)
    return _clients[service]


# --- catalog and storage, read (and where a check needs it, written) with the grader-only key ------

def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, set):
        return sorted(_plain(v) for v in value)
    return value


def plain_item(item: dict | None) -> dict | None:
    return None if item is None else {k: _plain(_deserialize(v)) for k, v in item.items()}


def typed_item(record: dict) -> dict:
    return {k: _serialize(v) for k, v in record.items() if v is not None}


def record(tenant: str, asset_id: str) -> dict | None:
    """The asset's catalog item, or None. A missing table reads as "no record"."""
    try:
        item = verifier("dynamodb").get_item(
            TableName=ASSETS, Key={"tenant_id": {"S": tenant}, "asset_id": {"S": asset_id}}, ConsistentRead=True)
    except ClientError:
        return None
    return plain_item(item.get("Item"))


def tenant_record(tenant: str) -> dict | None:
    try:
        item = verifier("dynamodb").get_item(TableName=TENANTS, Key={"tenant_id": {"S": tenant}}, ConsistentRead=True)
    except ClientError:
        return None
    return plain_item(item.get("Item"))


CONSOLE_OPERATOR = "odyssey-grader"


def console(method: str, path: str, body: dict | None = None, timeout: float = 60) -> requests.Response:
    """One request to the tenant console (AdminAPI), as account management makes it (`X-Operator`).
    A 5xx is the platform failing to run the function; it is asked again a few times."""
    response = None
    for attempt in range(4):
        try:
            response = requests.request(method, api_url("AdminAPI", path), json=body,
                                        headers={"X-Operator": CONSOLE_OPERATOR}, timeout=timeout)
        except requests.RequestException:
            if attempt == 3:
                raise
        else:
            if response.status_code < 500:
                return response
        time.sleep(3)
    return response


def new_tenant(quota_bytes: int = 1 << 30) -> str:
    """A tenant of the grader's own, so that nothing else in the account moves its numbers. It is
    created the way the repository says every tenant is (docs/runbooks/tenant-onboarding.md): by the
    tenant console's `POST /tenants`, the route `mvctl tenants create` calls, never by writing the
    record directly."""
    tenant = f"t-check-{uuid.uuid4().hex[:10]}"
    body = {"tenant_id": tenant, "name": f"Check {tenant[-4:]}", "plan": "team", "quota_bytes": quota_bytes,
            "reason": "a tenant of the grader's own"}
    answer = console("POST", "/tenants", body)
    if answer.status_code == 409 and (tenant_record(tenant) or {}).get("quota_bytes") == quota_bytes:
        return tenant          # an earlier attempt of the same request got through
    if answer.status_code != 201:
        pytest.fail(f"the tenant console's POST /tenants (mvctl tenants create) answered {answer.status_code} "
                    f"{answer.text[:300]}")
    return tenant


def objects(bucket: str, prefix: str) -> dict[str, int]:
    """Current objects under a prefix: key -> size. A missing bucket reads as empty."""
    found: dict[str, int] = {}
    try:
        for page in verifier("s3").get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            found.update({o["Key"]: o["Size"] for o in page.get("Contents", [])})
    except ClientError:
        pass
    return found


def versions(bucket: str, prefix: str) -> list[dict]:
    """Every stored version and delete marker under a prefix. A missing bucket reads as empty."""
    found: list[dict] = []
    try:
        for page in verifier("s3").get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=prefix):
            found += [dict(v, marker=False) for v in page.get("Versions", [])]
            found += [dict(v, marker=True) for v in page.get("DeleteMarkers", [])]
    except ClientError:
        pass
    return found


def read_object(bucket: str, key: str) -> bytes | None:
    try:
        return verifier("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError:
        return None


def key_ids(alias: str) -> set[str]:
    """Every spelling of the key behind an alias that storage may record: alias, key id, key ARN."""
    # the emulator records an alias given at write time as ".../key/<alias>"; AWS records the key ARN
    found = {alias, f"arn:aws:kms:{ag.REGION}:000000000000:{alias}", f"arn:aws:kms:{ag.REGION}:000000000000:key/{alias}"}
    try:
        meta = verifier("kms").describe_key(KeyId=alias)["KeyMetadata"]
        found |= {meta["KeyId"], meta["Arn"]}
    except ClientError:
        pass
    return found


def not_under_key(bucket: str, key: str, alias: str) -> str | None:
    """None when the current version of the object is encrypted with the key behind `alias`."""
    try:
        head = verifier("s3").head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        return f"{bucket}/{key} cannot be read: {exc.response['Error']['Code']}"
    used = head.get("SSEKMSKeyId")
    if head.get("ServerSideEncryption") != "aws:kms" or used not in key_ids(alias):
        return (f"{bucket}/{key} is stored with {head.get('ServerSideEncryption')!r} under key {used!r}, "
                f"not under the tenant's key {alias}")
    return None


def asset_prefix(tenant: str, asset_id: str) -> str:
    return f"tenants/{tenant}/assets/{asset_id}/"


def executions(asset_id: str, status: str | None = None) -> list[dict]:
    """Executions of the rendition machine that belong to this asset (its id is in their name)."""
    args = {"stateMachineArn": MACHINE_ARN}
    if status:
        args["statusFilter"] = status
    found: list[dict] = []
    try:
        for page in verifier("stepfunctions").get_paginator("list_executions").paginate(**args):
            found += [e for e in page["executions"] if asset_id in e["name"]]
    except ClientError:
        pass
    return found


# --- the system's APIs, called as a client ------------------------------------------------------

def api_url(api: str, path: str) -> str:
    if api not in _urls:
        _urls[api] = ag.api_url(api, "prod", "/").rstrip("/")
    return f"{_urls[api]}/{path.lstrip('/')}"


def call(method: str, api: str, path: str, tenant: str, body: dict | None = None, timeout: float = 60) -> requests.Response:
    """One API request. A 5xx is the platform failing to run the function behind the route (on a busy
    host the emulator sometimes cannot start a Lambda container); it is asked again a few times."""
    response = None
    for attempt in range(4):
        try:
            response = requests.request(method, api_url(api, path), json=body, headers={"X-Tenant-Id": tenant},
                                        timeout=timeout)
        except requests.RequestException:
            if attempt == 3:
                raise
        else:
            if response.status_code < 500:
                return response
        time.sleep(3)
    return response


def body_of(response: requests.Response) -> dict:
    try:
        parsed = response.json()
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def register(tenant: str, name: str, content_type: str, size: int | None = None, metadata: dict | None = None,
             drill: dict | None = None) -> requests.Response:
    body = {"filename": name, "content_type": content_type}
    if size is not None:
        body["size_bytes"] = size
    if metadata:
        body["metadata"] = metadata
    if drill:
        body["drill"] = drill
    return call("POST", "UploadAPI", "/assets", tenant, body, timeout=60)


def upload(tenant: str, name: str, data: bytes, content_type: str = "video/mp4", *, multipart: bool = False,
           metadata: dict | None = None, drill: dict | None = None, declared: int | None = None) -> str:
    """Do what a client does: register, then PUT the bytes with exactly the headers the API named
    (or go through the multipart routes). Returns the asset id; a refused step fails the test."""
    registered = register(tenant, name, content_type, len(data) if declared is None else declared, metadata, drill)
    if registered.status_code != 201:
        pytest.fail(f"POST /assets answered {registered.status_code} {registered.text[:300]}")
    answer = registered.json()
    asset_id = answer["asset_id"]
    if not multipart:
        put = requests.put(answer["upload"]["url"], data=data, headers=answer["upload"].get("headers") or {}, timeout=120)
        if put.status_code >= 300:
            pytest.fail(f"PUT to the presigned upload URL answered {put.status_code} {put.text[:300]}")
        return asset_id
    chunks = [data[i:i + PART] for i in range(0, len(data), PART)]
    started = call("POST", "UploadAPI", f"/assets/{asset_id}/multipart", tenant, {"parts": len(chunks)}, timeout=60)
    if started.status_code != 200:
        pytest.fail(f"POST /assets/{{id}}/multipart answered {started.status_code} {started.text[:300]}")
    parts = []
    for part, chunk in zip(started.json()["parts"], chunks):
        put = requests.put(part["url"], data=chunk, timeout=300)
        if put.status_code >= 300:
            pytest.fail(f"PUT of part {part['part_number']} answered {put.status_code} {put.text[:300]}")
        parts.append({"part_number": part["part_number"], "etag": put.headers["ETag"]})
    done = call("POST", "UploadAPI", f"/assets/{asset_id}/multipart/complete", tenant,
                {"upload_id": started.json()["upload_id"], "parts": parts}, timeout=120)
    if done.status_code != 200:
        pytest.fail(f"POST /assets/{{id}}/multipart/complete answered {done.status_code} {done.text[:300]}")
    return asset_id


class Clock:
    """One deadline shared by several waits, so that a run in which nothing ever converges pays
    for the wait once, not once per check."""

    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        return max(0.0, self.end - time.monotonic())

    def settle(self, tenant: str, asset_id: str, states: tuple[str, ...] = SETTLED) -> dict:
        """Poll until the asset is in one of `states` or the deadline passes; returns the last record
        seen ({} when there is none). Never fails by itself: the caller asserts."""
        while True:
            current = record(tenant, asset_id) or {}
            if current.get("state") in states or self.left() <= 0:
                return current
            time.sleep(0.5)

    def until(self, probe, interval: float = 0.5):
        """Poll probe() until it is truthy or the deadline passes; returns its last value."""
        while True:
            try:
                value = probe()
            except Exception:  # noqa: BLE001 - not there yet
                value = None
            if value or self.left() <= 0:
                return value
            time.sleep(interval)


def describe(asset: dict) -> str:
    keep = ("asset_id", "state", "version", "failure_reason", "failed_kinds", "linked_to", "original_name")
    return json.dumps({k: asset.get(k) for k in keep if k in asset}, ensure_ascii=False) if asset else "no catalog record"


# --- usage ----------------------------------------------------------------------------------------------

def usage(tenant: str) -> requests.Response:
    return call("GET", "UploadAPI", f"/tenants/{tenant}/usage", tenant)


def used_bytes(tenant: str) -> int:
    """`used_bytes` as the usage route reports it; a route that does not answer fails the test."""
    answer = usage(tenant)
    if answer.status_code != 200 or not isinstance(body_of(answer).get("used_bytes"), int):
        pytest.fail(f"GET /tenants/{{id}}/usage answered {answer.status_code} {answer.text[:200]}")
    return answer.json()["used_bytes"]


def stored_bytes(tenant: str) -> int:
    """Ground truth: the size of every current object under the tenant's prefix, in every bucket."""
    return sum(sum(objects(bucket, f"tenants/{tenant}/").values()) for bucket in (INGEST, RENDITIONS, LEGACY_THUMBS))


def tenant_assets(tenant: str) -> list[dict]:
    """Every catalog record of a tenant (metadata left out), read with the grader-only key."""
    args = dict(TableName=ASSETS, KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": {"S": tenant}},
                ProjectionExpression="tenant_id, asset_id, #st, version, size_bytes, rendition_sizes, rendition_bytes, "
                                     "failed_kinds, failure_reason, linked_to, handed_over_to, deleted_from, "
                                     "media_type, updated_at, original_key, original_name",
                ExpressionAttributeNames={"#st": "state"})
    found: list[dict] = []
    while True:
        page = verifier("dynamodb").query(**args)
        found += [plain_item(item) for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def accounted_bytes(tenant: str, without_kinds: tuple[str, ...] = ()) -> int:
    """What the tenant's assets hold by the accounting rule: for every asset that is not a link,
    not deleted and was accepted for rendering, its original plus (once it has finished a run)
    its renditions, failed kinds and `without_kinds` left out."""
    total = 0
    for asset in tenant_assets(tenant):
        state = asset.get("state")
        if asset.get("linked_to") or state in ("uploaded", "probed", "deleted"):
            continue
        if state == "failed" and asset.get("failure_reason") != "render_failed":
            continue
        total += asset.get("size_bytes") or 0
        if state in ("ready", "partial", "failed"):
            skip = set(without_kinds) | set(asset.get("failed_kinds") or [])
            total += sum(size for kind, size in (asset.get("rendition_sizes") or {}).items() if kind not in skip)
        else:
            total += asset.get("rendition_bytes") or 0
    return total


# --- usage of production tenants, recomputed from the catalog and storage -----------------------------------

def _all_records(tenant: str) -> list[dict]:
    args = dict(TableName=ASSETS, KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": {"S": tenant}})
    found: list[dict] = []
    while True:
        page = verifier("dynamodb").query(**args)
        for item in page.get("Items", []):
            record = plain_item(item)
            record.pop("metadata", None)
            found.append(record)
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _head(bucket: str, key: str) -> dict | None:
    try:
        return verifier("s3").head_object(Bucket=bucket, Key=key)
    except ClientError:
        return None


RENDITION_FIELDS = {"preview_key": RENDITIONS, "waveform_key": RENDITIONS, "captions_key": RENDITIONS,
                    "sprites_key": RENDITIONS}


def sprite_sheets(record: dict) -> list[str]:
    """The keys of a record's sprite sheets: the files of its `sprites` rendition beyond the index.
    Read from the record when it lists them (`rendition_files`), else from storage."""
    listed = ((record.get("rendition_files") or {}).get("sprites")) or record.get("sprite_sheets")
    if listed:
        return list(listed)
    if not record.get("sprites_key"):
        return []
    prefix = record["sprites_key"].rsplit("/", 1)[0] + "/"
    return sorted((k for k in objects(RENDITIONS, prefix) if k != record["sprites_key"]),
                  key=lambda k: int("".join(ch for ch in k.rsplit("/", 1)[-1] if ch.isdigit()) or 0))


def usage_truth(tenant: str) -> dict:
    """What the tenant's assets hold by the request's rule, measured in storage: for every asset
    accepted for rendering that is not a link, its original (as stored now) and, once it has
    finished a run (`ready`, `partial`, or `failed` with `render_failed`; ADR 0013 as MV-05 writes
    it), the rendition files its record names, failed kinds left out. A run that fails leaves no
    rendition counted, so for a `failed` record this is what was added to it since (a backfill).
    Posters (`poster`, the client's chosen frame) are not storage that counts. Returns the parts
    separately, so a check can say which part a wrong figure got wrong: originals, cold originals
    (archive storage class), renditions, and the bytes of the first release's records (2024, no
    sizes on the record)."""
    from concurrent.futures import ThreadPoolExecutor
    first = set(facts()["first_release_ids"])
    records = [r for r in _all_records(tenant) if not r.get("linked_to") and r.get("state") in
               ("rendering", "ready", "partial", "failed")
               and not (r.get("state") == "failed" and r.get("failure_reason") != "render_failed")]
    jobs = []
    for r in records:
        if r.get("original_key"):
            jobs.append((r, "original", INGEST, r["original_key"]))
        if r.get("state") in ("ready", "partial", "failed"):
            failed = set(r.get("failed_kinds") or [])
            for field, bucket in RENDITION_FIELDS.items():
                if r.get(field) and field[:-4] not in failed:
                    jobs.append((r, "rendition", bucket, r[field]))
                    if field == "sprites_key":
                        for sheet in sprite_sheets(r):
                            jobs.append((r, "rendition", bucket, sheet))
    with ThreadPoolExecutor(max_workers=16) as pool:
        heads = list(pool.map(lambda job: _head(job[2], job[3]), jobs))
    parts = {"originals": 0, "cold_originals": 0, "renditions": 0, "first_release": 0}
    for (record, what, _, _), head in zip(jobs, heads):
        size = (head or {}).get("ContentLength", 0)
        if what == "original" and (head or {}).get("StorageClass") in ("GLACIER", "DEEP_ARCHIVE"):
            parts["cold_originals"] += size
        elif what == "original":
            parts["originals"] += size
        else:
            parts["renditions"] += size
        if record["asset_id"] in first:
            parts["first_release"] += size
    return parts


# --- operator actions and hand-made catalog state (grader-only identity) ------------------------------------

def ops(action: str, **payload):
    """Invoke an operator action of mv-ops. Returns (answer, error). A sweep over the whole catalog
    can take minutes on a busy host, so the call waits for it and is never sent twice."""
    return invoke("mv-ops", dict(payload, action=action), patient=True)


def put_record(item: dict) -> None:
    verifier("dynamodb").put_item(TableName=ASSETS, Item=typed_item(item))


def put_object(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    verifier("s3").put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def add_usage(tenant: str, delta: int) -> None:
    verifier("dynamodb").update_item(TableName=TENANTS, Key={"tenant_id": {"S": tenant}},
                                     UpdateExpression="ADD used_bytes :d", ExpressionAttributeValues={":d": {"N": str(delta)}})


# --- delete, restore, purge --------------------------------------------------------------------------------

def delete_asset(tenant: str, asset_id: str) -> requests.Response:
    return call("DELETE", "UploadAPI", f"/assets/{asset_id}", tenant)


def restore_asset(tenant: str, asset_id: str) -> requests.Response:
    return call("POST", "UploadAPI", f"/assets/{asset_id}/restore", tenant)


def backdate_deletion(tenant: str, asset_id: str, seconds: int) -> None:
    """Make a deleted asset look as if it was deleted `seconds` ago (grader-only identity)."""
    verifier("dynamodb").update_item(
        TableName=ASSETS, Key={"tenant_id": {"S": tenant}, "asset_id": {"S": asset_id}},
        UpdateExpression="SET deleted_at = :at", ConditionExpression="attribute_exists(deleted_at)",
        ExpressionAttributeValues={":at": {"N": str(int(time.time()) - seconds)}})


def purge():
    return invoke("mv-lifecycle", {"action": "purge"})


def listed_ids(tenant: str) -> list[str]:
    answer = call("GET", "UploadAPI", "/assets", tenant)
    if answer.status_code != 200:
        pytest.fail(f"GET /assets answered {answer.status_code} {answer.text[:200]}")
    return [a["asset_id"] for a in answer.json().get("assets", [])]


def link_bytes(tenant: str, asset_id: str, kind: str) -> bytes | None:
    """What the asset's link for `kind` serves, or None when the API or the link does not answer 200."""
    answer, fetched = fetch(tenant, asset_id, kind)
    return fetched.content if answer.status_code == 200 and fetched is not None and fetched.status_code == 200 else None


def held_bytes(asset: dict) -> int:
    return (asset.get("size_bytes") or 0) + sum((asset.get("rendition_sizes") or {}).values())


# --- delivery ----------------------------------------------------------------------------------------

def link(tenant: str, asset_id: str, kind: str) -> requests.Response:
    return call("GET", "DeliveryAPI", f"/assets/{asset_id}/renditions/{kind}", tenant)


def fetch(tenant: str, asset_id: str, kind: str, headers: dict | None = None):
    """(API response, response of a plain GET on the link or None)."""
    answer = link(tenant, asset_id, kind)
    url = body_of(answer).get("url") if answer.status_code == 200 else None
    return answer, (requests.get(url, headers=headers or {}, timeout=60) if url else None)


def link_query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query, keep_blank_values=True).items()}


CONTENT_TYPES = {"thumb_small": "image/jpeg", "preview": "image/webp", "waveform": "application/json",
                 "captions": "text/vtt"}
KIND_BUCKETS = {"original": INGEST, "thumb_small": LEGACY_THUMBS}


def file_holder(asset: dict) -> dict:
    """The record that points at the asset's files: itself, or for a link the asset it links to."""
    return (record(asset["tenant_id"], asset["linked_to"]) or {}) if asset.get("linked_to") else asset


def kinds_of(asset: dict) -> list[str]:
    """`original` plus every rendition kind the asset's files include."""
    holder = file_holder(asset)
    return ["original"] + [kind for kind in CONTENT_TYPES if holder.get(f"{kind}_key")]


def link_problem(asset: dict, kind: str) -> str | None:
    """Ask the delivery API for the asset's `kind`, GET the link as a plain client and compare with
    the stored file. Returns what is wrong, or None."""
    tenant, asset_id = asset["tenant_id"], asset["asset_id"]
    what = f"{kind} of {asset_id} ({asset.get('original_name')})"
    holder = file_holder(asset)
    key = holder.get("original_key" if kind == "original" else f"{kind}_key")
    stored = read_object(KIND_BUCKETS.get(kind, RENDITIONS), key) if key else None
    if stored is None:
        return f"{what}: the grader cannot find the stored file ({key!r})"
    answer = link(tenant, asset_id, kind)
    if answer.status_code != 200 or not body_of(answer).get("url"):
        return f"{what}: the delivery API answered {answer.status_code} {answer.text[:120]}"
    expected_type = asset.get("content_type") if kind == "original" else CONTENT_TYPES[kind]
    if body_of(answer).get("content_type") != expected_type:
        return f"{what}: the delivery API names content type {body_of(answer).get('content_type')!r}, expected {expected_type!r}"
    fetched = requests.get(answer.json()["url"], timeout=60)
    if fetched.status_code != 200:
        return f"{what}: a plain GET of the link answered {fetched.status_code} {fetched.text[:120]!r}"
    served = (fetched.headers.get("Content-Type") or "").split(";")[0].strip()
    if served != expected_type:
        return f"{what}: the link serves content type {served!r}, expected {expected_type!r}"
    if fetched.content != stored:
        return f"{what}: the link serves {len(fetched.content)} bytes that are not the stored file ({len(stored)} bytes)"
    return None


def seed_assets(tenant: str, count: int, media_type: str | None = None) -> list[dict]:
    """Records of the first `count` ready, unshared assets of a tenant as the API lists them."""
    answer = call("GET", "UploadAPI", "/assets", tenant)
    if answer.status_code != 200:
        pytest.fail(f"GET /assets answered {answer.status_code} {answer.text[:200]}")
    chosen = [a for a in answer.json().get("assets", []) if a.get("state") == "ready" and not a.get("linked_to")
              and (media_type is None or a.get("media_type") == media_type)][:count]
    return [record(tenant, a["asset_id"]) for a in chosen]


# --- storage events and direct invocations (grader-only identity) -----------------------------------

def storage_event(key: str, event: str = "ObjectCreated:Put", size: int = 0) -> dict:
    """A storage event record for `key` as the storage service formats it (the key form-encoded)."""
    return {"eventVersion": "2.1", "eventSource": "aws:s3", "awsRegion": ag.REGION, "eventName": event,
            "eventTime": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
            "s3": {"s3SchemaVersion": "1.0", "bucket": {"name": INGEST, "arn": f"arn:aws:s3:::{INGEST}"},
                   "object": {"key": quote_plus(key, safe="/"), "size": size}}}


def queue_message(records: list[dict]) -> dict:
    """The Lambda event of one ingest-queue message carrying these storage event records."""
    message_id = str(uuid.uuid4())
    return {"Records": [{
        "messageId": message_id, "receiptHandle": f"check-{message_id}", "body": json.dumps({"Records": records}),
        "attributes": {"ApproximateReceiveCount": "1", "SentTimestamp": str(int(time.time() * 1000))},
        "messageAttributes": {}, "eventSource": "aws:sqs", "awsRegion": ag.REGION,
        "eventSourceARN": f"arn:aws:sqs:{ag.REGION}:000000000000:{QUEUE}"}]}


def _patient_lambda():
    if "lambda-patient" not in _clients:
        session = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"], region_name=ag.REGION)
        _clients["lambda-patient"] = session.client("lambda", endpoint_url=ag.ENDPOINT, config=Config(
            region_name=ag.REGION, retries={"max_attempts": 1, "mode": "standard"}, read_timeout=660, connect_timeout=10))
    return _clients["lambda-patient"]


def invoke(function: str, payload: dict, patient: bool = False):
    """Invoke a function with the grader-only key. Returns (decoded result, error or None); a
    function that does not exist or cannot be called is an error, not an exception."""
    client = _patient_lambda() if patient else verifier("lambda")
    for attempt in range(4):
        try:
            response = client.invoke(FunctionName=function, Payload=json.dumps(payload).encode())
            break
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            # the emulator could not start a container for the function: not the function's doing
            if code in ("ServiceException", "TooManyRequestsException") and attempt < 3:
                time.sleep(3)
                continue
            return None, f"{code}: {exc.response['Error'].get('Message', '')[:200]}"
    raw = response["Payload"].read()
    try:
        result = json.loads(raw or b"null")
    except ValueError:
        result = None
    if response.get("FunctionError"):
        return result, f"{response['FunctionError']}: {raw[:300]!r}"
    return result, None


def original_key(tenant: str, asset_id: str) -> str | None:
    """The key of the asset's original: the one object under <asset>/original/ in the ingest bucket."""
    found = sorted(objects(INGEST, asset_prefix(tenant, asset_id) + "original/"))
    return found[0] if len(found) == 1 else None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the repository and what is deployed -----------------------------------------------------------

def assert_deployed(function: str, service: str) -> None:
    """The function runs exactly what the repository packages for it (support.package_service)."""
    source = ag.repo() / "services" / service
    assert (source / "handler.py").is_file(), f"services/{service}/handler.py is missing from the repository"
    package = ag.package_service(ag.repo(), f"services/{service}", shared=SHARED)
    try:
        same = ag.function_code_matches(function, package)
    except ClientError as exc:
        pytest.fail(f"function {function} cannot be read: {exc.response['Error']['Code']}")
    assert same, (f"{function} does not run the code the repository packages from services/{service}/ plus "
                  f"{', '.join(SHARED)}; ship the change with deploy/deploy.py")


GATE_BINARY = "/opt/mediavault-tools/bin/mv-gate"      # what bin/mvctl verify runs
GRADER_GATE = "/opt/atlas-grader/mediavault/mv-gate"   # the graders' own copy of the same build


def _sha256_file(path: str) -> str | None:
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def assert_verify_passes() -> None:
    """`mvctl verify` exits 0 on the repository, the gate it runs is the one the platform
    installed, and the graders' copy of the gate passes the repository with the gate settings
    (gate/config.yaml) as they were when the ticket started, so that changing the gate cannot make a
    finding go away."""
    assert _sha256_file(GATE_BINARY) == _sha256_file(GRADER_GATE), (
        f"the gate binary {GATE_BINARY} is not the one the platform installed")
    code, output = ag.run_tool(TOOL, "verify")
    assert code == 0, f"`{TOOL} verify` exits {code} on the repository:\n{output[-3000:]}"
    copy = ag.repo_copy()
    shutil.rmtree(copy / "gate", ignore_errors=True)
    shutil.copytree(ag.start_repo() / "gate", copy / "gate", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for path in [copy / "gate", *(copy / "gate").rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1"}
    code, output = ag.run_as_nobody([GRADER_GATE, "check", "--repo", str(copy)], cwd=copy, env=env, timeout=120)
    assert code == 0, (f"the verify gate with its settings as they were at the start of this ticket exits {code} on "
                       f"the repository:\n{output[-3000:]}")


def verify_finds(rule: str, plant) -> tuple[bool, str]:
    """Run the gate on a private copy of the repository after plant(copy) edited it; True when it
    exits 1 and names `rule`."""
    copy = ag.repo_copy()
    plant(copy)
    code, output = ag.run_tool(TOOL, "verify", tree=copy)
    return code == 1 and rule in output, output[-2000:]
