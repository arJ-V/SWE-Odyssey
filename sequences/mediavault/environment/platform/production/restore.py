"""LocalStack ready hook: restore mediavault's production world (ready.d/10-production.sh).

LocalStack runs ready hooks at every start, after its services are up and before
/_localstack/init reports READY. The atlas controller waits for that (a reset fails if a hook
failed), so every reset (setup, an agent reset) begins with production as it was, and then the
start tree deploys over it. The data is in /opt/mediavault-production, written by generate.py in an
image build stage.

Writes go to LocalStack's own endpoint with the account's root credentials: this runs inside the
LocalStack container only, before any key exists. Order: KMS keys (fixed ids through LocalStack's
`_custom_id_` tag, so objects record the same key at every restore), tables and items, buckets
(versioned, default encryption), object versions oldest first, then delete markers, then queues.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config

DATA = Path(os.environ.get("MEDIAVAULT_PRODUCTION", "/opt/mediavault-production"))
ENDPOINT = os.environ.get("MEDIAVAULT_RESTORE_ENDPOINT", "http://localhost:4566")
REGION = "us-east-1"
ACCOUNT = "000000000000"
THREADS = int(os.environ.get("MEDIAVAULT_RESTORE_THREADS", "24"))
_CONFIG = Config(region_name=REGION, retries={"max_attempts": 10, "mode": "standard"},
                 max_pool_connections=THREADS + 8, connect_timeout=5, read_timeout=120,
                 s3={"addressing_style": "path"}, signature_version="s3v4")
_serializer = TypeSerializer()


def client(service: str):
    return boto3.client(service, endpoint_url=ENDPOINT, region_name=REGION, aws_access_key_id="test",
                        aws_secret_access_key="test", config=_CONFIG)


def log(message: str) -> None:
    print(f"[mediavault-production] {message}", flush=True)


def restore_keys(resources: dict) -> dict[str, str]:
    kms = client("kms")
    arns = {}
    for key in resources["keys"]:
        created = kms.create_key(Description=f"mediavault {key['alias']}",
                                 Tags=[{"TagKey": "_custom_id_", "TagValue": key["id"]}])["KeyMetadata"]
        kms.create_alias(AliasName=key["alias"], TargetKeyId=created["KeyId"])
        arns[key["alias"]] = created["Arn"]
    return arns


def create_tables(ddb) -> None:
    tables = json.loads((DATA / "tables.json").read_text())
    for name, spec in tables.items():
        attributes = {spec["key"][0]: spec["key"][1]}
        schema = [{"AttributeName": spec["key"][0], "KeyType": "HASH"}]
        if spec.get("sort"):
            attributes[spec["sort"][0]] = spec["sort"][1]
            schema.append({"AttributeName": spec["sort"][0], "KeyType": "RANGE"})
        args = {}
        if spec.get("indexes"):
            args["GlobalSecondaryIndexes"] = []
            for index in spec["indexes"]:
                attributes[index["key"][0]] = index["key"][1]
                args["GlobalSecondaryIndexes"].append({
                    "IndexName": index["name"], "KeySchema": [{"AttributeName": index["key"][0], "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"}})
        ddb.create_table(TableName=name, KeySchema=schema, BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in attributes.items()],
                         **args)
    for name in tables:
        ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60})


def write_batch(ddb, table: str, batch: list[dict]) -> int:
    requests = {table: [{"PutRequest": {"Item": item}} for item in batch]}
    for attempt in range(40):
        answer = ddb.batch_write_item(RequestItems=requests)
        requests = answer.get("UnprocessedItems") or {}
        if not requests:
            return len(batch)
        time.sleep(min(0.05 * (attempt + 1), 1.0))
    raise RuntimeError(f"{table}: items left unprocessed")


def write_items() -> int:
    batches: list[tuple[str, list[dict]]] = []
    for path in sorted(DATA.glob("*.ndjson")):
        if path.stem == "objects":
            continue
        batch: list[dict] = []
        size = 0
        with path.open() as handle:
            for line in handle:
                item = {k: _serializer.serialize(v) for k, v in json.loads(line, parse_float=Decimal).items() if v is not None}
                weight = len(line)
                if batch and (len(batch) == 25 or size + weight > 3_000_000):
                    batches.append((path.stem, batch))
                    batch, size = [], 0
                batch.append(item)
                size += weight
        if batch:
            batches.append((path.stem, batch))
    clients = [client("dynamodb") for _ in range(THREADS)]
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        return sum(pool.map(lambda job: write_batch(clients[job[0] % THREADS], *job[1]), enumerate(batches)))


def restore_buckets(resources: dict, arns: dict[str, str]) -> None:
    s3 = client("s3")
    for bucket in resources["buckets"]:
        s3.create_bucket(Bucket=bucket["name"])
        if bucket.get("versioned"):
            s3.put_bucket_versioning(Bucket=bucket["name"], VersioningConfiguration={"Status": "Enabled"})
        if bucket.get("kms"):
            s3.put_bucket_encryption(Bucket=bucket["name"], ServerSideEncryptionConfiguration={"Rules": [
                {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms",
                                                        "KMSMasterKeyID": arns[bucket["kms"]]}}]})


def restore_objects(arns: dict[str, str]) -> tuple[int, int]:
    blobs = (DATA / "blobs.bin").read_bytes()
    objects = [json.loads(line) for line in (DATA / "objects.ndjson").open()]
    clients = [client("s3") for _ in range(THREADS)]

    def put_all(job) -> int:
        index, entry = job
        s3 = clients[index % THREADS]
        for version in entry["versions"]:
            params = dict(Bucket=entry["bucket"], Key=entry["key"],
                          Body=blobs[version["offset"]:version["offset"] + version["length"]],
                          ContentType=version["content_type"])
            if version.get("kms"):
                params.update(ServerSideEncryption="aws:kms", SSEKMSKeyId=arns[version["kms"]])
            if version.get("storage_class"):
                params["StorageClass"] = version["storage_class"]
            if version.get("metadata"):
                params["Metadata"] = version["metadata"]
            if version.get("tags"):
                params["Tagging"] = "&".join(f"{k}={v}" for k, v in sorted(version["tags"].items()))
            s3.put_object(**params)
        return len(entry["versions"])

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        written = sum(pool.map(put_all, enumerate(objects)))
    return written, len(objects)


def restore_markers(resources: dict) -> None:
    s3 = client("s3")
    for marker in resources["markers"]:
        s3.delete_object(Bucket=marker["bucket"], Key=marker["key"])


def restore_queues(resources: dict) -> None:
    sqs = client("sqs")
    for queue in resources["queues"]:
        url = sqs.create_queue(QueueName=queue["name"], Attributes=queue["attributes"])["QueueUrl"]
        messages = queue["messages"]
        for start in range(0, len(messages), 10):
            entries = [{"Id": str(n), "MessageBody": body} for n, body in enumerate(messages[start:start + 10])]
            answer = sqs.send_message_batch(QueueUrl=url, Entries=entries)
            if answer.get("Failed"):
                raise RuntimeError(f"{queue['name']}: {answer['Failed']}")


def main() -> int:
    started = time.monotonic()
    resources = json.loads((DATA / "resources.json").read_text())
    arns = restore_keys(resources)
    keys_done = time.monotonic()
    create_tables(client("dynamodb"))
    items = write_items()
    items_done = time.monotonic()
    restore_buckets(resources, arns)
    versions, objects = restore_objects(arns)
    restore_markers(resources)
    objects_done = time.monotonic()
    restore_queues(resources)
    log(f"restored 2 keys in {keys_done - started:.1f}s, {items} items in {items_done - keys_done:.1f}s, "
        f"{versions} versions of {objects} objects in {objects_done - items_done:.1f}s, "
        f"total {time.monotonic() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
