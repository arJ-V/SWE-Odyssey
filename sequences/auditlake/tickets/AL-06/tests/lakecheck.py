"""Grader-side view of the auditlake platform (the same file ships with every ticket of the sequence).

Nothing here imports the repository under test. It re-states the documented formats (the object
encoding, the index items, the chain rules of the ADRs) and reads or seeds the live platform with
the grader-only identity.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import random
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import requests
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import BotoCoreError, ClientError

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

LAKE, INDEX, VAULT, VAULT_BACKUP, LEGACY = "al-lake", "lake_index", "token_vault", "token_vault_backup", "al-legacy-raw"
GENESIS = "0" * 64
SHARED = ("common", "taxonomy", "policy")
ADMIN_KEYS = {"t-acme": "adm-acme-4f1c9e7a", "t-borealis": "adm-borealis-91d0c2b5",
              "t-harbor": "adm-harbor-6be83f10", "t-nimbus": "adm-nimbus-c57a2e44"}
_ser, _de = TypeSerializer().serialize, TypeDeserializer().deserialize
_clients: dict = {}


def client(service: str, verifier: bool = True):
    key = (service, verifier)
    if key not in _clients:
        _clients[key] = ag.client(service, verifier=verifier)
    return _clients[key]


# --- small things -------------------------------------------------------------------------------------

def fresh_tenant() -> str:
    return "t-g" + uuid.uuid4().hex[:10]


def fake_token() -> str:
    return "tok_" + uuid.uuid4().hex[:24]


def ts(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def now() -> datetime:
    return datetime.now(timezone.utc)


def past_day(min_days: int = 400, max_days: int = 1500) -> datetime:
    """Midnight UTC of a random day well in the past (outside the sample data)."""
    day = now() - timedelta(days=random.randint(min_days, max_days))
    return day.replace(hour=0, minute=0, second=0, microsecond=0)


def event(tenant: str, when: datetime, event_type: str = "user.login", fields: dict | None = None,
          event_id: str | None = None) -> dict:
    """A conforming event with made-up tokens in the personal fields."""
    defaults = {
        "user.login": lambda: {"actor_email": fake_token(), "actor_ip": fake_token(), "method": "password", "outcome": "success"},
        "user.password_change": lambda: {"actor_email": fake_token(), "actor_ip": fake_token(), "initiated_by": "user"},
        "invoice.paid": lambda: {"invoice_id": "inv-" + uuid.uuid4().hex[:6], "amount_minor": 1250, "currency": "EUR", "payer_email": fake_token()},
        "admin.role_grant": lambda: {"actor_email": fake_token(), "target_email": fake_token(), "role": "auditor"},
        "api.key_create": lambda: {"actor_email": fake_token(), "key_id": "key-" + uuid.uuid4().hex[:5], "scopes": "read"},
        "session.revoke": lambda: {"actor_email": fake_token(), "target_email": fake_token(), "session_id": uuid.uuid4().hex[:8]},
    }
    source = {"user": "svc-accounts", "invoice": "svc-billing"}.get(event_type.split(".")[0], "svc-admin")
    return {"id": event_id or "evt_" + uuid.uuid4().hex[:24], "ts": ts(when), "tenant": tenant, "type": event_type,
            "source": source, "fields": dict(defaults[event_type](), **(fields or {}))}


# --- the object encoding (docs/architecture.md, common/codec.py at the base) ------------------------------

def order(events: list[dict]) -> list[dict]:
    return sorted(events, key=lambda e: (e["ts"], e["id"]))


def encode(events: list[dict], member_events: int = 200) -> bytes:
    lines = [(json.dumps(e, sort_keys=True, separators=(",", ":")) + "\n").encode() for e in order(events)]
    if not lines:
        return gzip.compress(b"", compresslevel=6, mtime=0)
    return b"".join(gzip.compress(b"".join(lines[i:i + member_events]), compresslevel=6, mtime=0)
                    for i in range(0, len(lines), member_events))


def decode(data: bytes) -> list[dict]:
    return [json.loads(line) for line in gzip.decompress(data).splitlines() if line.strip()]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the index -----------------------------------------------------------------------------------------

def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, set)):
        return [_plain(v) for v in value]
    return value


def entries(tenant: str, dt: str) -> list[dict]:
    """Every index item of the partition in sort-key order ([] when the table is missing)."""
    request = {"TableName": INDEX, "ConsistentRead": True, "KeyConditionExpression": "pk = :pk",
               "ExpressionAttributeValues": {":pk": {"S": f"{dt}#{tenant}"}}}
    items = []
    while True:
        page = client("dynamodb").query(**request)
        items += [{k: _plain(_de(v)) for k, v in item.items()} for item in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return items
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def is_part(entry: dict) -> bool:
    return len(entry["part"]) == 5 and entry["part"].isdigit()


def is_record(entry: dict) -> bool:
    part, _, rest = entry["part"].partition("/m")
    return len(part) == 5 and part.isdigit() and len(rest) == 2 and rest.isdigit()


def parts(tenant: str, dt: str) -> list[dict]:
    return [e for e in entries(tenant, dt) if is_part(e)]


def records(tenant: str, dt: str, number: int | None = None) -> list[dict]:
    found = [e for e in entries(tenant, dt) if is_record(e)]
    return [e for e in found if number is None or int(e["part"][:5]) == number]


def dates_of(tenant: str) -> list[str]:
    """The dates for which the index has a partition of this tenant."""
    request = {"TableName": INDEX, "ProjectionExpression": "pk", "FilterExpression": "contains(pk, :t)",
               "ExpressionAttributeValues": {":t": {"S": f"#{tenant}"}}, "ConsistentRead": True}
    found = set()
    while True:
        page = client("dynamodb").scan(**request)
        found |= {item["pk"]["S"].split("#")[0] for item in page["Items"] if item["pk"]["S"].endswith(f"#{tenant}")}
        if "LastEvaluatedKey" not in page:
            return sorted(found)
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def get_object(key: str, version: str | None = None, bucket: str = LAKE) -> bytes | None:
    try:
        args = {"Bucket": bucket, "Key": key}
        if version:
            args["VersionId"] = version
        return client("s3").get_object(**args)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404", "NoSuchVersion", "NoSuchBucket"):
            return None
        raise


def versions(key: str, bucket: str = LAKE) -> tuple[list[dict], list[dict]]:
    """(versions, delete markers) stored for exactly this key."""
    found, markers, request = [], [], {"Bucket": bucket, "Prefix": key}
    while True:
        page = client("s3").list_object_versions(**request)
        found += [v for v in page.get("Versions", []) if v["Key"] == key]
        markers += [v for v in page.get("DeleteMarkers", []) if v["Key"] == key]
        if not page.get("IsTruncated"):
            return found, markers
        request["KeyMarker"], request["VersionIdMarker"] = page["NextKeyMarker"], page["NextVersionIdMarker"]


def states(tenant: str, dt: str) -> list[dict]:
    """One dict per part, in order: {"part", "entry", "records", "state" (newest item that is not a
    repair), "expired"}."""
    listing = entries(tenant, dt)
    out = []
    for entry in listing:
        if not is_part(entry):
            continue
        history = [r for r in listing if is_record(r) and r["part"].startswith(entry["part"] + "/")]
        content = [r for r in history if r.get("kind") != "repair"]
        state = content[-1] if content else entry
        out.append({"part": entry["part"], "entry": entry, "records": history, "state": state,
                    "expired": state.get("kind") == "expired"})
    return out


def current_events(tenant: str, dt: str | None = None) -> list[dict]:
    """The events currently stored for the tenant (one date or all), read straight from the objects."""
    found = []
    for date in ([dt] if dt else dates_of(tenant)):
        for item in states(tenant, date):
            if item["expired"]:
                continue
            body = get_object(item["entry"]["key"])
            if body is not None:
                found += decode(body)
    return found


def verify(tenant: str, dt: str) -> list[str]:
    """What is wrong with the partition's chain by the rules of ADR 0002 and ADR 0003 ([] = verifies)."""
    listing = entries(tenant, dt)
    part_items = [e for e in listing if is_part(e)]
    if not part_items:
        return [f"{dt} {tenant}: no parts in the index"]
    problems, previous = [], GENESIS
    claimed = {r["part"] for r in listing if is_record(r)}
    for position, part in enumerate(part_items, 1):
        name = part["part"]
        if int(name) != position:
            problems.append(f"part {name}: expected part {position:05d} (gap in part numbers)")
        if part.get("prev_hash") != previous:
            problems.append(f"part {name}: prev_hash {str(part.get('prev_hash'))[:12]} != sha256 of the part before it {previous[:12]}")
        previous = part.get("sha256")
        history = [r for r in listing if is_record(r) and r["part"].startswith(name + "/")]
        claimed -= {r["part"] for r in history}
        relinks = {}
        for record in history:
            if record.get("kind") == "repair":
                relinks.update(record.get("relinks") or {})
        state, removed, recorded = part.get("sha256"), False, {part.get("sha256")}
        for sequence, record in enumerate(history, 1):
            if record["part"] != f"{name}/m{sequence:02d}":
                problems.append(f"record {record['part']}: expected {name}/m{sequence:02d} (gap in record numbers)")
            link = relinks.get(record["part"], record.get("prev_hash"))
            if link != state:
                problems.append(f"record {record['part']}: prev_hash {str(link)[:12]} != the state it replaces {str(state)[:12]}")
            kind = record.get("kind")
            if kind == "expired":
                if record.get("sha256") != link:
                    problems.append(f"record {record['part']}: expired record does not keep the removed object's hash")
                removed = True
            elif kind == "repair":
                if record.get("sha256") not in recorded:
                    problems.append(f"record {record['part']}: repair record points at a hash that was never recorded")
            elif kind == "rewrite":
                removed = False
            else:
                problems.append(f"record {record['part']}: unknown kind {kind!r}")
            state = record.get("sha256")
            recorded.add(state)
        if removed:
            stored, markers = versions(part["key"])
            if stored or markers:
                problems.append(f"part {name}: expired but {len(stored)} version(s) of {part['key']} are still stored")
        else:
            body = get_object(part["key"])
            if body is None:
                problems.append(f"part {name}: object {part['key']} is missing")
            elif sha256(body) != state:
                problems.append(f"part {name}: object hashes to {sha256(body)[:12]}, the index says {str(state)[:12]}")
    for name in sorted(claimed):
        problems.append(f"record {name} belongs to no part")
    return problems


def assert_verifies(tenant: str, dt: str) -> None:
    problems = verify(tenant, dt)
    assert not problems, f"partition {dt} of {tenant} does not verify: " + "; ".join(problems[:6])


# --- seeding with the grader-only identity ---------------------------------------------------------------

_seeded: dict = {}


def put_item(item: dict, table: str = INDEX) -> None:
    client("dynamodb").put_item(TableName=table, Item={k: _ser(v) for k, v in item.items()})


def object_key(tenant: str, dt: str, number: int) -> str:
    return f"dt={dt}/tenant={tenant}/part-{number:05d}.jsonl.gz"


def seed_part(tenant: str, dt: str, events: list[dict], *, kind: str = "data", body: bytes | None = None,
              prev_hash: str | None = None, member_events: int = 200, extra: dict | None = None) -> dict:
    """Write one more part of the partition directly: the object and its index item, properly linked.

    The grader remembers the last part it seeded in a partition, so a series of parts does not read the
    index each time. (No grader seeds a part into a partition after the platform has appended one.)"""
    if (tenant, dt) in _seeded:
        count, last = _seeded[(tenant, dt)]
    else:
        existing = parts(tenant, dt)
        count, last = len(existing), (existing[-1]["sha256"] if existing else GENESIS)
    number = count + 1
    key = object_key(tenant, dt, number)
    body = encode(events, member_events) if body is None else body
    ordered = order(events)
    _seeded[(tenant, dt)] = (number, sha256(body))
    entry = {"pk": f"{dt}#{tenant}", "part": f"{number:05d}", "kind": kind, "key": key, "sha256": sha256(body),
             "prev_hash": prev_hash if prev_hash is not None else last,
             "bytes": len(body), "count": len(ordered), "min_ts": ordered[0]["ts"] if ordered else "",
             "max_ts": ordered[-1]["ts"] if ordered else "", "written_at": ts(now()), **(extra or {})}
    client("s3").put_object(Bucket=LAKE, Key=key, Body=body)
    put_item(entry)
    return entry


def seed_record(tenant: str, dt: str, number: int, events: list[dict] | None, *, prev_hash: str, kind: str = "rewrite",
                reason: str = "seeded", sequence: int | None = None, write_object: bool = True,
                extra: dict | None = None) -> dict:
    """Write a record for a part directly (and, unless told otherwise, the object it describes)."""
    key = object_key(tenant, dt, number)
    sequence = sequence or len(records(tenant, dt, number)) + 1
    ordered = order(events or [])
    body = encode(ordered)
    record = {"pk": f"{dt}#{tenant}", "part": f"{number:05d}/m{sequence:02d}", "kind": kind, "key": key,
              "sha256": sha256(body), "prev_hash": prev_hash, "bytes": len(body), "count": len(ordered),
              "min_ts": ordered[0]["ts"] if ordered else "", "max_ts": ordered[-1]["ts"] if ordered else "",
              "reason": reason, "written_at": ts(now()), **(extra or {})}
    if write_object:
        client("s3").put_object(Bucket=LAKE, Key=key, Body=body)
    put_item(record)
    return record


# --- driving the platform ------------------------------------------------------------------------------

def _invoker(verifier: bool):
    """A Lambda client that waits as long as a function may run and never sends an invocation twice."""
    key = ("lambda-invoke", verifier)
    if key not in _clients:
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"] if verifier else None, region_name=ag.REGION)
        _clients[key] = session.client("lambda", endpoint_url=ag.ENDPOINT, config=Config(
            region_name=ag.REGION, retries={"max_attempts": 1, "mode": "standard"}, read_timeout=320, connect_timeout=10))
    return _clients[key]


def invoke(function: str, payload: dict, *, verifier: bool = True) -> tuple[object, str | None]:
    """Invoke a function synchronously -> (decoded result, FunctionError or None). A missing function
    is a failed check, not an error of the grader."""
    try:
        response = _invoker(verifier).invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    except ClientError as exc:
        pytest.fail(f"could not invoke {function}: {exc.response['Error']['Code']}")
    except BotoCoreError as exc:
        pytest.fail(f"invoking {function} did not answer: {exc}")
    raw = response["Payload"].read().decode() or "null"
    try:
        result = json.loads(raw)
    except ValueError:
        result = raw
    return result, response.get("FunctionError")


def op(name: str, **parameters) -> dict:
    """Run a maintenance operation on al-ops; the invocation itself must not fail."""
    result, error = invoke("al-ops", {"op": name, **parameters})
    if error:
        pytest.fail(f"al-ops failed running {name} {parameters}: {str(result)[:600]}")
    if not isinstance(result, dict):
        pytest.fail(f"al-ops answered {name} with {str(result)[:300]} instead of an object")
    return result


def op_ok(name: str, **parameters) -> dict:
    result = op(name, **parameters)
    if result.get("status") != "ok":
        pytest.fail(f"operation {name} {parameters} answered {json.dumps(result)[:600]}")
    return result


def stream_batch(events: list[dict], *, arrival: datetime | None = None, shard: str = "shardId-000000000000") -> dict:
    """The invocation event the stream's event source mapping would send for these events."""
    base = random.randrange(10**40, 10**41)
    stamp = (arrival or now()).timestamp()
    return {"Records": [{
        "kinesis": {"kinesisSchemaVersion": "1.0", "partitionKey": e["tenant"], "sequenceNumber": str(base + i),
                    "data": base64.b64encode(json.dumps(e, sort_keys=True).encode()).decode(),
                    "approximateArrivalTimestamp": stamp},
        "eventSource": "aws:kinesis", "eventVersion": "1.0", "eventID": f"{shard}:{base + i}",
        "eventName": "aws:kinesis:record", "invokeIdentityArn": "arn:aws:iam::000000000000:role/al-collector-role",
        "awsRegion": "us-east-1", "eventSourceARN": "arn:aws:kinesis:us-east-1:000000000000:stream/audit-stream"}
        for i, e in enumerate(events)]}


def collect(events: list[dict], *, arrival: datetime | None = None) -> dict:
    """Hand a batch to the collector as the stream would; the invocation must succeed."""
    result, error = invoke("al-collector", stream_batch(events, arrival=arrival))
    if error:
        pytest.fail(f"al-collector failed on a batch of {len(events)} event(s): {str(result)[:600]}")
    return result


def api(parameters: dict, headers: dict | None = None) -> requests.Response:
    """GET /events on QueryAPI, stage prod."""
    url = ag.api_url("QueryAPI", "prod", "/events")
    return requests.get(url, params=parameters, headers=headers or {}, timeout=60)


def code_matches(function: str, directory: str) -> bool:
    """The deployed function runs what the grading copy of the repository packages for it."""
    package = ag.package_service(ag.repo(), f"services/{directory}", shared=SHARED)
    try:
        return ag.function_code_matches(function, package)
    except ClientError:
        return False


def assert_code_matches(functions: dict[str, str]) -> None:
    stale = [name for name, directory in functions.items() if not code_matches(name, directory)]
    assert not stale, (f"{', '.join(stale)}: the deployed code is not what the repository packages "
                       f"(services/<name>/ plus common/, taxonomy/, policy/); ship changes with deploy/deploy.py")


def wait_events(tenant: str, count: int, timeout: float, what: str) -> list[dict]:
    """Poll until at least `count` events of the tenant are stored; returns them."""
    return ag.wait_until(lambda: (lambda found: found if len(found) >= count else None)(current_events(tenant)),
                         timeout, what, interval=2.0)


# --- the vault (docs/adr/0004-tokenization.md, common/crypto.py at the base) -------------------------------

import hmac as _hmac  # noqa: E402

PROOFS, ERASURE_QUEUE = "al-proofs", "erasure-requests"


def data_key(tenant: str) -> bytes:
    """The tenant's data key in clear, unwrapped with the grader-only identity."""
    item = client("dynamodb").get_item(TableName=VAULT, Key={"pk": {"S": f"{tenant}#datakey"}}, ConsistentRead=True).get("Item")
    assert item, f"the vault has no data key for {tenant}"
    return client("kms").decrypt(CiphertextBlob=base64.b64decode(item["wrapped"]["S"]),
                                 EncryptionContext={"tenant": tenant})["Plaintext"]


def unseal(key: bytes, blob: str) -> str | None:
    """Open a sealed vault value; None when it is empty or does not authenticate."""
    try:
        raw = base64.b64decode(blob)
    except ValueError:
        return None
    if len(raw) < 48:
        return None
    nonce, cipher, tag = raw[:16], raw[16:-32], raw[-32:]
    if not _hmac.compare_digest(tag, _hmac.new(key, b"tag" + nonce + cipher, hashlib.sha256).digest()):
        return None
    stream, counter = b"", 0
    while len(stream) < len(cipher):
        stream += _hmac.new(key, b"stream" + nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(a ^ b for a, b in zip(cipher, stream)).decode("utf-8", "replace")


def vault_items(tenant: str, table: str = VAULT) -> list[dict]:
    """Every item of the tenant in the vault table (or its backup), as plain dicts."""
    request = {"TableName": table, "ConsistentRead": True, "FilterExpression": "begins_with(pk, :p)",
               "ExpressionAttributeValues": {":p": {"S": f"{tenant}#"}}}
    items = []
    while True:
        page = client("dynamodb").scan(**request)
        items += [{k: _plain(_de(v)) for k, v in item.items()} for item in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return items
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def vault_values(tenant: str, table: str = VAULT) -> dict[str, str]:
    """token -> value for every item of the tenant in the table whose sealed value can still be opened."""
    key = data_key(tenant)
    values = {}
    for item in vault_items(tenant, table):
        if isinstance(item.get("ct"), str) and item["ct"]:
            value = unseal(key, item["ct"])
            if value is not None:
                values[item["pk"].split("#", 1)[1]] = value
    return values


def send_erasure(request: dict) -> None:
    """Put an erasure request on the queue (a missing queue is a failed check)."""
    sqs = client("sqs")
    try:
        url = sqs.get_queue_url(QueueName=ERASURE_QUEUE)["QueueUrl"]
        sqs.send_message(QueueUrl=url, MessageBody=json.dumps(request))
    except ClientError as exc:
        pytest.fail(f"could not send to the {ERASURE_QUEUE} queue: {exc.response['Error']['Code']}")


def proof_body(tenant: str, request_id: str) -> bytes | None:
    return get_object(f"{tenant}/{request_id}.json", bucket=PROOFS)


def wait_proof(tenant: str, request_id: str, timeout: float = 90) -> dict:
    body = ag.wait_until(lambda: proof_body(tenant, request_id), timeout,
                         f"the proof al-proofs/{tenant}/{request_id}.json to be written", interval=2.0)
    try:
        return json.loads(body)
    except ValueError:
        pytest.fail(f"the proof of {request_id} is not JSON: {body[:200]!r}")


def trusted_verify() -> tuple[int, str]:
    """`lakectl verify` on the grading copy of the repository, run with the gate of the step's start
    tree (bin/lakectl and gate/ as they were before the agent's turn), as an unprivileged user."""
    import shutil
    tree = ag.repo_copy()
    for relative in ("gate", "bin/lakectl"):
        target, source = tree / relative, ag.start_repo() / relative
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy(source, target)
    for path in [tree / "gate", tree / "bin" / "lakectl", *(tree / "gate").rglob("*")]:
        path.chmod(0o755 if path.is_dir() or path.name == "lakectl" else 0o644)
    return ag.run_tool("lakectl", "verify", tree=tree)
