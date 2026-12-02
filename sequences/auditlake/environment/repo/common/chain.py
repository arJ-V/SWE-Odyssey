"""Verification of a partition's hash chain (docs/adr/0002-hash-chain.md).

Read-only: it recomputes the hash of every stored object and follows the links recorded in the
index. `lakectl verify-chain` prints what verify() returns.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from common import codec, config, partition


def partitions(tenant: str | None = None, dt: str | None = None) -> list[tuple[str, str]]:
    """(tenant, dt) of every partition in the index, optionally narrowed."""
    ddb = config.client("dynamodb")
    request = {"TableName": config.INDEX_TABLE, "ProjectionExpression": "pk"}
    found = set()
    while True:
        page = ddb.scan(**request)
        for item in page["Items"]:
            date, _, owner = item["pk"]["S"].partition("#")
            if (tenant is None or owner == tenant) and (dt is None or date == dt):
                found.add((owner, date))
        if "LastEvaluatedKey" not in page:
            return sorted(found)
        request["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _versions(key: str) -> int:
    s3 = config.client("s3")
    count, request = 0, {"Bucket": config.LAKE_BUCKET, "Prefix": key}
    while True:
        page = s3.list_object_versions(**request)
        count += sum(1 for group in ("Versions", "DeleteMarkers") for item in page.get(group, []) if item["Key"] == key)
        if not page.get("IsTruncated"):
            return count
        request["KeyMarker"], request["VersionIdMarker"] = page["NextKeyMarker"], page["NextVersionIdMarker"]


def _object_hash(key: str) -> str | None:
    try:
        body = config.client("s3").get_object(Bucket=config.LAKE_BUCKET, Key=key)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return codec.sha256(body)


def verify(tenant: str, dt: str) -> list[str]:
    """Everything that is wrong with the partition's chain; an empty list means it verifies."""
    listing = partition.entries(tenant, dt)
    parts = [entry for entry in listing if partition.is_part(entry)]
    records: dict[int, list[dict]] = {}
    for entry in listing:
        if partition.is_record(entry):
            records.setdefault(partition.part_number(entry), []).append(entry)
    problems = []
    if not parts:
        return [f"{dt} {tenant}: no parts in the index"]
    previous = partition.GENESIS
    for position, part in enumerate(parts, 1):
        name = part["part"]
        if partition.part_number(part) != position:
            problems.append(f"part {name}: expected part {position:05d} here (part numbers have a gap)")
        if part["prev_hash"] != previous:
            problems.append(f"part {name}: prev_hash {part['prev_hash'][:12]} is not the sha256 of the part before it ({previous[:12]})")
        previous = part["sha256"]

        # The part's own history: each record continues from the state before it.
        history = records.pop(partition.part_number(part), [])
        relinks = {}
        for record in history:
            if record["kind"] == "repair":
                relinks.update(record.get("relinks") or {})
        state, removed, recorded = part["sha256"], False, {part["sha256"]}
        for sequence, record in enumerate(history, 1):
            if record["part"] != f"{name}/m{sequence:02d}":
                problems.append(f"record {record['part']}: expected {name}/m{sequence:02d} here (record numbers have a gap)")
            link = relinks.get(record["part"], record["prev_hash"])
            if link != state:
                problems.append(f"record {record['part']}: prev_hash {link[:12]} is not the sha256 of the state it replaces ({state[:12]})")
            if record["kind"] == "expired":
                if record["sha256"] != link:
                    problems.append(f"record {record['part']}: an expired record must keep the hash of the object it removed")
                removed = True
            elif record["kind"] == "repair":
                if record["sha256"] not in recorded:
                    problems.append(f"record {record['part']}: a repair record may only point at a hash recorded before it")
            elif record["kind"] != "rewrite":
                problems.append(f"record {record['part']}: unknown kind {record['kind']}")
            else:
                removed = False
            state = record["sha256"]
            recorded.add(state)

        if removed:
            if _versions(part["key"]):
                problems.append(f"part {name}: expired, but versions of {part['key']} are still stored")
        else:
            actual = _object_hash(part["key"])
            if actual is None:
                problems.append(f"part {name}: object {part['key']} is missing")
            elif actual != state:
                problems.append(f"part {name}: object {part['key']} has sha256 {actual[:12]}, the index says {state[:12]}")
    for number in sorted(records):
        problems.append(f"record(s) for part {number:05d}, which is not in the index")
    return problems
