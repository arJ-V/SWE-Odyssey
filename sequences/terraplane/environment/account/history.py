"""The sample account's production world from before the repository's first commit: the data its
services wrote, and the changes people made in the console, replayed from the account's CloudTrail export.

Platform side only: the controller (controller.py, setup-report) runs this inside the LocalStack
container after the setup's deploy, with generate.py's document on stdin, against LocalStack directly.
Nothing of it is in the workstation or the repository.

1. Production data: the ledger entries into each environment's ledger table, and the objects into
   their buckets, wherever the table or bucket exists (an object only when its key is absent).
2. The console changes, in time order. A create is replayed only when its object does not exist (and
   what follows it only when it was); an inline policy only when the role has none by that name; an
   object written under another environment's key only while the bucket is still in dev search's state
   (the shared-state era).

Idempotent.
"""

import concurrent.futures
import json
import sys

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

_clients = {}


def client(service: str, region: str = "us-east-1"):
    if (service, region) not in _clients:
        _clients[(service, region)] = boto3.client(
            service, endpoint_url="http://localhost:4566", region_name=region, aws_access_key_id="test",
            aws_secret_access_key="test", config=Config(retries={"max_attempts": 5, "mode": "standard"}))
    return _clients[(service, region)]


def log(message: str) -> None:
    print(message, flush=True)


def _regional(service: str, region: str):
    return client(service, region)


def _missing(call) -> bool:
    try:
        call()
        return False
    except ClientError:
        return True


def _queue(name: str, region: str) -> str | None:
    try:
        return _regional("sqs", region).get_queue_url(QueueName=name)["QueueUrl"]
    except ClientError:
        return None


def _key(alias: str, region: str) -> str | None:
    try:
        return _regional("kms", region).describe_key(KeyId=alias)["KeyMetadata"]["KeyId"]
    except ClientError:
        return None


def _production(data: dict) -> None:
    """The data the services wrote before the repository existed."""
    ddb, s3 = client("dynamodb"), client("s3")
    entries = data.get("ledger", [])
    for env in ("dev", "prod"):
        table = f"tp-{env}-payments-ledger"
        if _missing(lambda: ddb.describe_table(TableName=table)):
            continue
        for start in range(0, len(entries), 25):
            pending = {table: [{"PutRequest": {"Item": {k: ({"N": str(v)} if isinstance(v, int) else {"S": str(v)})
                                                        for k, v in item.items()}}}
                               for item in entries[start:start + 25]]}
            while pending:
                pending = ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}
    spec, written = data.get("objects", {}), 0
    for entry in spec.get("buckets", []):
        bucket = entry["bucket"]
        if _missing(lambda: s3.head_bucket(Bucket=bucket)):
            continue
        present = set()
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
            present |= {o["Key"] for o in page.get("Contents", [])}
        rows = [r for r in spec["rows"][entry["rows"]][:entry["count"]] if r["key"] not in present]
        bodies = [(r["key"], json.dumps({k: v for k, v in r.items() if k != "key"}, sort_keys=True).encode())
                  for r in rows]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda kb: s3.put_object(Bucket=bucket, Key=kb[0], Body=kb[1]), bodies))
        written += len(bodies)
    log(f"production data: {len(entries)} ledger entries per table, {written} object(s) written")


def _replay(acct: str, text: str) -> None:
    doc = json.loads(text.replace("{acct}", acct))
    _production(doc.get("Production", {}))
    records = sorted(doc["Records"], key=lambda r: r["eventTime"])
    skipped: set[str] = set()       # objects whose create was not replayed: later events on them are not either
    replayed = 0
    for record in records:
        if record.get("readOnly"):
            continue
        handler = _HANDLERS.get(record["eventName"])
        if handler and handler(record["requestParameters"], record["awsRegion"], record, skipped):
            replayed += 1
    log(f"account history: {replayed} change(s)")


def _put_role_policy(p, region, record, skipped) -> bool:
    iam = client("iam", "us-east-1")
    if _missing(lambda: iam.get_role(RoleName=p["roleName"])):
        return False
    if p["policyName"] in iam.list_role_policies(RoleName=p["roleName"])["PolicyNames"]:
        skipped.add(f"{p['roleName']}/{p['policyName']}")      # it exists: someone owns it now
        return False
    iam.put_role_policy(RoleName=p["roleName"], PolicyName=p["policyName"], PolicyDocument=p["policyDocument"])
    return True


def _update_table(p, region, record, skipped) -> bool:
    ddb = _regional("dynamodb", region)
    try:
        table = ddb.describe_table(TableName=p["tableName"])["Table"]
    except ClientError:
        return False
    if table.get("DeletionProtectionEnabled") is not p["deletionProtectionEnabled"]:
        ddb.update_table(TableName=p["tableName"], DeletionProtectionEnabled=p["deletionProtectionEnabled"])
    return True


def _update_backups(p, region, record, skipped) -> bool:
    ddb = _regional("dynamodb", region)
    if _missing(lambda: ddb.describe_table(TableName=p["tableName"])):
        return False
    ddb.update_continuous_backups(TableName=p["tableName"], PointInTimeRecoverySpecification={
        "PointInTimeRecoveryEnabled": p["pointInTimeRecoverySpecification"]["pointInTimeRecoveryEnabled"]})
    return True


def _set_queue_attributes(p, region, record, skipped) -> bool:
    name = p["queueUrl"].rsplit("/", 1)[-1]
    url = _queue(name, region)
    if not url or name in skipped:
        return False
    _regional("sqs", region).set_queue_attributes(QueueUrl=url, Attributes=p["attributes"])
    return True


def _set_subscription_attributes(p, region, record, skipped) -> bool:
    sns = _regional("sns", region)
    topic = p["subscriptionArn"].rsplit(":", 1)[0]
    endpoints = {r["ARN"] for r in record.get("resources", [])}
    try:
        subscriptions = sns.list_subscriptions_by_topic(TopicArn=topic)["Subscriptions"]
    except ClientError:
        return False
    found = [s["SubscriptionArn"] for s in subscriptions if s.get("Endpoint") in endpoints]
    for arn in found:
        sns.set_subscription_attributes(SubscriptionArn=arn, AttributeName=p["attributeName"],
                                        AttributeValue=p["attributeValue"])
    return bool(found)


def _create_alias(p, region, record, skipped) -> bool:
    kms = _regional("kms", region)
    target = _key(p["targetKeyId"], region)
    if not target or _key(p["aliasName"], region):
        skipped.add(p["aliasName"])
        return False
    kms.create_alias(AliasName=p["aliasName"], TargetKeyId=target)
    return True


def _create_bucket(p, region, record, skipped) -> bool:
    s3 = _regional("s3", region)
    if not _missing(lambda: s3.head_bucket(Bucket=p["bucketName"])):
        skipped.add(p["bucketName"])
        return False
    config = p.get("CreateBucketConfiguration")
    s3.create_bucket(Bucket=p["bucketName"], **({"CreateBucketConfiguration": config} if config else {}))
    return True


def _put_object(p, region, record, skipped) -> bool:
    s3 = _regional("s3", region)
    bucket, key = p["bucketName"], p["key"]
    if bucket in skipped or _missing(lambda: s3.head_bucket(Bucket=bucket)) or \
            not _missing(lambda: s3.head_object(Bucket=bucket, Key=key)):
        return False
    extra = {}
    if p.get("x-amz-server-side-encryption") == "aws:kms":
        if not _key(p["x-amz-server-side-encryption-aws-kms-key-id"], region):
            return False
        try:
            dev_state = client("s3").get_object(Bucket="tp-tfstate", Key="dev/search/terraform.tfstate")["Body"].read()
        except ClientError:
            return False
        if bucket.encode() not in dev_state:
            return False
        extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": p["x-amz-server-side-encryption-aws-kms-key-id"]}
    body = json.dumps({"key": key, "written": record["eventTime"]}, sort_keys=True).encode()
    s3.put_object(Bucket=bucket, Key=key, Body=body, **extra)
    return True


def _create_queue(p, region, record, skipped) -> bool:
    if _queue(p["queueName"], region):
        skipped.add(p["queueName"])
        return False
    _regional("sqs", region).create_queue(QueueName=p["queueName"], Attributes=p.get("attributes", {}))
    return True


def _send_message(p, region, record, skipped) -> bool:
    name = p["queueUrl"].rsplit("/", 1)[-1]
    url = _queue(name, region)
    if not url or name in skipped:
        return False
    _regional("sqs", region).send_message(QueueUrl=url, MessageBody=p["messageBody"])
    return True


_HANDLERS = {"PutRolePolicy": _put_role_policy, "UpdateTable": _update_table,
             "UpdateContinuousBackups": _update_backups, "SetQueueAttributes": _set_queue_attributes,
             "SetSubscriptionAttributes": _set_subscription_attributes, "CreateAlias": _create_alias,
             "CreateBucket": _create_bucket, "PutObject": _put_object, "CreateQueue": _create_queue,
             "SendMessage": _send_message}


if __name__ == "__main__":
    _replay(sys.argv[1] if len(sys.argv) > 1 else "000000000000", sys.stdin.read())
