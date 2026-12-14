"""LocalStack ready hook: restore ledgerline's production world (ready.d/10-production.py).

LocalStack runs ready hooks on every start, after its services are up and before
/_localstack/init reports READY. The atlas controller waits for that (the reset fails if a hook
failed), so every reset (setup, an agent reset) begins with production as it was, and then the
start tree deploys over it. The data is in /opt/ledgerline-production, written by generate.py in an
image build stage.

Writes go to LocalStack's own endpoint with the account's root credentials: this runs inside the
LocalStack container only, before any key exists.
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config

DATA = Path(os.environ.get("LEDGERLINE_PRODUCTION", "/opt/ledgerline-production"))
ENDPOINT = os.environ.get("LEDGERLINE_RESTORE_ENDPOINT", "http://localhost:4566")
REGION = "us-east-1"
ACCOUNT = "000000000000"
THREADS = int(os.environ.get("LEDGERLINE_RESTORE_THREADS", "24"))
_CONFIG = Config(region_name=REGION, retries={"max_attempts": 10, "mode": "standard"},
                 max_pool_connections=THREADS + 8, connect_timeout=5, read_timeout=120)
_serializer = TypeSerializer()


def client(service: str):
    return boto3.client(service, endpoint_url=ENDPOINT, region_name=REGION, aws_access_key_id="test",
                        aws_secret_access_key="test", config=_CONFIG)


def log(message: str) -> None:
    print(f"[ledgerline-production] {message}", flush=True)


def create_tables(ddb) -> None:
    tables = json.loads((DATA / "tables.json").read_text())
    existing = set(ddb.list_tables().get("TableNames", []))
    for name, spec in tables.items():
        if name in existing:
            continue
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
                index_schema = [{"AttributeName": index["key"][0], "KeyType": "HASH"}]
                if index.get("sort"):
                    attributes[index["sort"][0]] = index["sort"][1]
                    index_schema.append({"AttributeName": index["sort"][0], "KeyType": "RANGE"})
                args["GlobalSecondaryIndexes"].append({"IndexName": index["name"], "KeySchema": index_schema,
                                                       "Projection": {"ProjectionType": "ALL"}})
        ddb.create_table(TableName=name, KeySchema=schema, BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in attributes.items()],
                         **args)
    for name, spec in tables.items():
        ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60})
        if spec.get("ttl"):
            ddb.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": spec["ttl"]})


def load_items() -> list[tuple[str, dict]]:
    out = []
    for path in sorted(DATA.glob("*.ndjson")):
        table = path.stem
        with path.open() as handle:
            for line in handle:
                row = json.loads(line)
                out.append((table, {k: _serializer.serialize(v) for k, v in row.items() if v is not None}))
    return out


def write_batch(ddb, table: str, batch: list[dict]) -> int:
    requests = {table: [{"PutRequest": {"Item": item}} for item in batch]}
    for attempt in range(30):
        answer = ddb.batch_write_item(RequestItems=requests)
        requests = answer.get("UnprocessedItems") or {}
        if not requests:
            return len(batch)
        time.sleep(min(0.05 * (attempt + 1), 1.0))
    raise RuntimeError(f"{table}: items left unprocessed")


def write_items(items: list[tuple[str, dict]]) -> None:
    batches: list[tuple[str, list[dict]]] = []
    current: dict[str, list[dict]] = {}
    for table, item in items:
        bucket = current.setdefault(table, [])
        bucket.append(item)
        if len(bucket) == 25:
            batches.append((table, bucket))
            current[table] = []
    batches += [(table, bucket) for table, bucket in current.items() if bucket]
    clients = [client("dynamodb") for _ in range(THREADS)]
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        written = sum(pool.map(lambda job: write_batch(clients[job[0] % THREADS], *job[1]), enumerate(batches)))
    if written != len(items):
        raise RuntimeError(f"wrote {written} of {len(items)} items")


def restore_other(resources: dict) -> None:
    ssm = client("ssm")
    for parameter in resources["ssm"]:
        ssm.put_parameter(Name=parameter["name"], Value=parameter["value"], Type=parameter["type"], Overwrite=True)

    sqs = client("sqs")
    urls = {}
    for queue in resources["queues"]:
        url = sqs.create_queue(QueueName=queue["name"], Attributes=queue["attributes"],
                               tags=queue.get("tags", {}))["QueueUrl"]
        urls[queue["name"]] = url
        fifo = queue["name"].endswith(".fifo")
        messages = queue["messages"]
        for start in range(0, len(messages), 10):
            entries = []
            for number, message in enumerate(messages[start:start + 10]):
                entry = {"Id": str(number), "MessageBody": message["body"]}
                if fifo:
                    entry.update(MessageGroupId=message["group"], MessageDeduplicationId=message["dedup"])
                entries.append(entry)
            answer = sqs.send_message_batch(QueueUrl=url, Entries=entries)
            if answer.get("Failed"):
                raise RuntimeError(f"{queue['name']}: {answer['Failed']}")

    iam = client("iam")
    for role in resources["iam_roles"]:
        iam.create_role(RoleName=role["name"], AssumeRolePolicyDocument=json.dumps(role["trust"]),
                        Description=f"created by hand {role['created']}")
        for name, document in role["inline"].items():
            iam.put_role_policy(RoleName=role["name"], PolicyName=name, PolicyDocument=json.dumps(document))

    events = client("events")
    for bus in resources["event_buses"]:
        events.create_event_bus(Name=bus)
    for rule in resources["event_rules"]:
        events.put_rule(Name=rule["name"], EventBusName=rule["bus"], EventPattern=json.dumps(rule["pattern"]),
                        Description=rule["description"], State="ENABLED")
        targets = [{"Id": t["Id"], "Arn": f"arn:aws:sqs:{REGION}:{ACCOUNT}:{t['queue']}"} for t in rule["targets"]]
        events.put_targets(Rule=rule["name"], EventBusName=rule["bus"], Targets=targets)

    s3 = client("s3")
    jobs = []
    for bucket in resources["buckets"]:
        s3.create_bucket(Bucket=bucket["name"])
        jobs += [(bucket["name"], obj) for obj in bucket["objects"]]
    clients = [client("s3") for _ in range(THREADS)]
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        list(pool.map(lambda job: clients[job[0] % THREADS].put_object(
            Bucket=job[1][0], Key=job[1][1]["key"], Body=job[1][1]["body"].encode(),
            ContentType=job[1][1]["content_type"]), enumerate(jobs)))


def main() -> int:
    started = time.monotonic()
    ddb = client("dynamodb")
    create_tables(ddb)
    tables_done = time.monotonic()
    items = load_items()
    write_items(items)
    items_done = time.monotonic()
    restore_other(json.loads((DATA / "resources.json").read_text()))
    log(f"restored {len(items)} items in {items_done - tables_done:.1f}s, tables {tables_done - started:.1f}s, "
        f"other resources {time.monotonic() - items_done:.1f}s, total {time.monotonic() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
