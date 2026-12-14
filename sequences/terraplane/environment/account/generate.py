"""Build the sample account's production world: its data and its CloudTrail export.

Platform side only. The controller image's build runs this (Dockerfile, target `controller`) and the
controller replays the result after the setup's deploy (controller.py, `account_history`). Nothing of
it is in the workstation or the repository.

    python3 generate.py OUT.json.gz

The output is one gzip'd JSON document:

    {"Production": {"ledger": [...], "objects": {...}},   # the data the services wrote
     "Records": [...]}                                    # the account's CloudTrail export

`Production` is the account's data as it stood before the repository's first commit (ledger entries,
statements, exports, audit logs, search snapshots), from `production/*.json`. `Records` are the
CloudTrail records of the console sessions people had in the account: the changes they made
(`WRITES`, replayed by history.py) among the read-only calls of the same sessions, which are
generated here from a fixed seed. The output is byte-identical for the same inputs.
"""

from __future__ import annotations

import gzip
import json
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 20251001

USERS = {
    "finance": ("finance-admin", "m.okafor"),
    "messaging": ("messaging-oncall", "j.lindqvist"),
    "platform": ("platform-eng", "s.varga"),
    "discovery": ("discovery-eng", "r.achebe"),
    "security": ("security-audit", "a.ferreira"),
    "payments": ("payments-oncall", "t.nakamura"),
    "indexer": ("tp-prod-search-indexer", "indexer"),
}

# The changes made in the console (and by one misconfigured indexer), in time order. Each is
# (time, user, event, source, region, request parameters[, resources]).
WRITES = [
    ("2025-11-03T14:22:41Z", "finance", "PutRolePolicy", "iam", "us-east-1", {
        "roleName": "tp-prod-billing-export-writer", "policyName": "finance-reconciliation",
        "policyDocument": json.dumps({"Version": "2012-10-17", "Statement": [{
            "Sid": "ReadStatementsForReconciliation", "Effect": "Allow", "Action": "s3:GetObject",
            "Resource": "arn:aws:s3:::tp-prod-payments-statements-{acct}/*"}]})}),
    ("2026-02-11T15:20:07Z", "payments", "UpdateContinuousBackups", "dynamodb", "us-east-1", {
        "tableName": "tp-dev-payments-ledger",
        "pointInTimeRecoverySpecification": {"pointInTimeRecoveryEnabled": True}}),
    ("2026-03-18T09:05:12Z", "finance", "UpdateTable", "dynamodb", "us-east-1", {
        "tableName": "tp-prod-payments-ledger", "deletionProtectionEnabled": True}),
    ("2026-03-18T09:06:40Z", "finance", "UpdateContinuousBackups", "dynamodb", "us-east-1", {
        "tableName": "tp-prod-payments-ledger",
        "pointInTimeRecoverySpecification": {"pointInTimeRecoveryEnabled": True}}),
    ("2026-08-14T02:41:09Z", "messaging", "SetQueueAttributes", "sqs", "us-east-1", {
        "queueUrl": "https://sqs.us-east-1.amazonaws.com/{acct}/tp-prod-notify-outbound-us-east-1",
        "attributes": {"DelaySeconds": "15", "MessageRetentionPeriod": "1209600", "RedrivePolicy": json.dumps({
            "deadLetterTargetArn": "arn:aws:sqs:us-east-1:{acct}:tp-prod-notify-outbound-dlq-us-east-1",
            "maxReceiveCount": 10})}}),
    ("2026-08-14T02:47:55Z", "messaging", "SetSubscriptionAttributes", "sns", "us-east-1", {
        "subscriptionArn": "arn:aws:sns:us-east-1:{acct}:tp-prod-notify-fanout:0b23de3c-18aa-4fb1-9739-6b303a8f878f",
        "attributeName": "FilterPolicy", "attributeValue": json.dumps({"channel": ["email", "push"]})},
     [{"ARN": "arn:aws:sqs:us-east-1:{acct}:tp-prod-notify-outbound-us-east-1", "type": "AWS::SQS::Queue"}]),
    ("2026-10-07T11:12:33Z", "platform", "CreateAlias", "kms", "us-east-1", {
        "aliasName": "alias/tp-staging-data", "targetKeyId": "alias/tp-prod-data"}),
    ("2026-10-21T15:03:27Z", "finance", "CreateBucket", "s3", "us-west-2", {
        "bucketName": "tp-prod-payments-statements-dr-{acct}", "Host": "s3.us-west-2.amazonaws.com",
        "CreateBucketConfiguration": {"LocationConstraint": "us-west-2"}}),
    ("2026-10-21T15:05:10Z", "finance", "PutObject", "s3", "us-west-2", {
        "bucketName": "tp-prod-payments-statements-dr-{acct}", "key": "dr-test/statement-1.json"}),
    ("2026-10-21T15:06:11Z", "finance", "PutObject", "s3", "us-west-2", {
        "bucketName": "tp-prod-payments-statements-dr-{acct}", "key": "dr-test/statement-2.json"}),
    ("2026-10-21T15:07:12Z", "finance", "PutObject", "s3", "us-west-2", {
        "bucketName": "tp-prod-payments-statements-dr-{acct}", "key": "dr-test/statement-3.json"}),
    ("2026-11-19T16:44:50Z", "discovery", "CreateQueue", "sqs", "us-east-1", {
        "queueName": "tp-dev-search-reindex", "attributes": {"VisibilityTimeout": "60"}}),
    ("2026-11-19T16:50:00Z", "discovery", "SendMessage", "sqs", "us-east-1", {
        "queueUrl": "https://sqs.us-east-1.amazonaws.com/{acct}/tp-dev-search-reindex",
        "messageBody": json.dumps({"reindex": "catalog-1", "test": True})}),
    ("2026-11-19T16:51:01Z", "discovery", "SendMessage", "sqs", "us-east-1", {
        "queueUrl": "https://sqs.us-east-1.amazonaws.com/{acct}/tp-dev-search-reindex",
        "messageBody": json.dumps({"reindex": "catalog-2", "test": True})}),
] + [
    (f"2026-12-04T09:{14 + 4 * i:02d}:{30 + i:02d}Z", "indexer", "PutObject", "s3", "us-east-1", {
        "bucketName": "tp-search-snapshots-{acct}", "key": f"snapshots/2026-12-04/index-{i + 1:03d}.json",
        "x-amz-server-side-encryption": "aws:kms", "x-amz-server-side-encryption-aws-kms-key-id": "alias/tp-dev-data"})
    for i in range(3)
]

ENVS = ("dev", "prod")
SERVICES = ("payments", "notify", "search", "billing-export", "audit", "platform")


def _read_calls(rng: random.Random) -> list[tuple[str, str, dict]]:
    """The read-only calls people make while they look around: (event, source, parameters)."""
    env, service = rng.choice(ENVS), rng.choice(SERVICES)
    role = rng.choice(["payments-worker", "billing-export-writer", "audit-writer", "reports-renderer"])
    queue = rng.choice([f"tp-{env}-payments-events", "tp-prod-notify-outbound-us-east-1", "tp-dev-notify-outbound",
                        "tp-search-reindex-us-east-1", f"tp-{env}-payments-events-dlq"])
    bucket = rng.choice([f"tp-{env}-payments-statements-{{acct}}", "tp-search-snapshots-{acct}",
                         f"tp-{env}-billing-export-files-{{acct}}", "tp-prod-audit-logs-{acct}"])
    return [
        ("DescribeTable", "dynamodb", {"tableName": f"tp-{env}-payments-ledger"}),
        ("GetRole", "iam", {"roleName": f"tp-{env}-{role}"}),
        ("GetQueueAttributes", "sqs", {"queueUrl": f"https://sqs.us-east-1.amazonaws.com/{{acct}}/{queue}",
                                       "attributeNames": ["All"]}),
        ("ListQueues", "sqs", {"queueNamePrefix": f"tp-{env}"}),
        ("ListRolePolicies", "iam", {"roleName": f"tp-{env}-{role}"}),
        ("ListSubscriptionsByTopic", "sns", {"topicArn": f"arn:aws:sns:us-east-1:{{acct}}:tp-{env}-notify-fanout"}),
        ("GetCallerIdentity", "sts", {}),
        ("GetParameter", "ssm", {"name": f"/tp/{env}/platform/release"}),
        ("ListAliases", "kms", {}),
        ("DescribeKey", "kms", {"keyId": f"alias/tp-{env}-data"}),
        ("GetBucketEncryption", "s3", {"bucketName": bucket, "encryption": ""}),
        ("ListBuckets", "s3", {}),
        ("ListTagsOfResource", "dynamodb", {"resourceArn": f"arn:aws:dynamodb:us-east-1:{{acct}}:table/tp-{env}-payments-ledger"}),
        ("GetBucketLifecycleConfiguration", "s3", {"bucketName": bucket, "lifecycle": ""}),
        ("ListObjectsV2", "s3", {"bucketName": bucket, "list-type": "2", "prefix": rng.choice(["", "statements/", "logs/"])}),
    ]


def _record(rng: random.Random, when: datetime, user: str, event: str, source: str, region: str, params: dict,
            read_only: bool, resources: list | None = None) -> dict:
    role, session = USERS[user]
    record = {
        "awsRegion": region,
        "eventID": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
        "eventName": event,
        "eventSource": f"{source}.amazonaws.com",
        "eventTime": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eventType": "AwsApiCall",
        "eventVersion": "1.09",
        "managementEvent": source != "s3" or event.startswith(("List", "Get", "CreateBucket")),
        "readOnly": read_only,
        "recipientAccountId": "{acct}",
        "requestID": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
        "requestParameters": params,
        "responseElements": None,
        "sourceIPAddress": f"203.0.113.{rng.randint(2, 254)}",
        "userAgent": "aws-sdk-go-v2/1.30.3" if user == "indexer" else "console.amazonaws.com",
        "userIdentity": {"accountId": "{acct}", "arn": f"arn:aws:sts::{{acct}}:assumed-role/{role}/{session}",
                         "sessionContext": {"sessionIssuer": {"type": "Role", "userName": role}},
                         "type": "AssumedRole"},
    }
    if resources:
        record["resources"] = resources
    return record


def records() -> list[dict]:
    rng = random.Random(SEED)
    out = []
    people = [u for u in USERS if u != "indexer"]
    # Console sessions: every few days someone looks around for a while.
    day = datetime(2025, 10, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 5, tzinfo=timezone.utc)
    while day < end:
        day += timedelta(days=rng.randint(2, 6))
        when = day.replace(hour=rng.randint(8, 19), minute=rng.randint(0, 59), second=rng.randint(0, 59))
        user = rng.choice(people)
        for _ in range(rng.randint(2, 7)):
            event, source, params = rng.choice(_read_calls(rng))
            out.append(_record(rng, when, user, event, source, "us-east-1", params, True))
            when += timedelta(seconds=rng.randint(4, 240))
    # The changes, each inside a session of its own user with a few reads around it.
    for entry in WRITES:
        stamp, user, event, source, region, params = entry[:6]
        resources = entry[6] if len(entry) > 6 else None
        when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if user != "indexer":
            for back in range(rng.randint(1, 4), 0, -1):
                ev, src, ps = rng.choice(_read_calls(rng))
                out.append(_record(rng, when - timedelta(seconds=37 * back), user, ev, src, region, ps, True))
        out.append(_record(rng, when, user, event, source, region, params, False, resources))
    out.sort(key=lambda r: (r["eventTime"], r["eventID"]))
    return out


def production() -> dict:
    return {"ledger": json.loads((HERE / "production" / "ledger.json").read_text()),
            "objects": json.loads((HERE / "production" / "objects.json").read_text())}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    doc = {"Production": production(), "Records": records()}
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    Path(sys.argv[1]).write_bytes(gzip.compress(data, mtime=0))
    writes = sum(1 for r in doc["Records"] if not r["readOnly"])
    print(f"{sys.argv[1]}: {len(doc['Records'])} CloudTrail records ({writes} changes), "
          f"{len(doc['Production']['ledger'])} ledger entries, {len(doc['Production']['objects']['buckets'])} buckets of objects")
    return 0


if __name__ == "__main__":
    sys.exit(main())
