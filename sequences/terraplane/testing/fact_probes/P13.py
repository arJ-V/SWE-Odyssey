"""P13: creation times are returned: SQS CreatedTimestamp and S3 CreationDate in whole seconds,
DynamoDB CreationDateTime, KMS CreationDate, IAM CreateDate; a recreated queue or bucket gets a later time.
"""

import json
import time

from _probe import Checks, client, tag

s = tag()
checks = Checks()
sqs, s3, ddb, kms, iam = (client(x) for x in ("sqs", "s3", "dynamodb", "kms", "iam"))


def queue_created(name: str) -> str:
    url = sqs.get_queue_url(QueueName=name)["QueueUrl"]
    return sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"]


def bucket_created(name: str):
    return next(b["CreationDate"] for b in s3.list_buckets()["Buckets"] if b["Name"] == name)


q, b = f"probe-p13-{s}-q", f"probe-p13-{s}-b"
sqs.create_queue(QueueName=q)
s3.create_bucket(Bucket=b)
t_queue, t_bucket = queue_created(q), bucket_created(b)
ddb.create_table(TableName=f"probe-p13-{s}", KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                 AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
t_table = ddb.describe_table(TableName=f"probe-p13-{s}")["Table"]["CreationDateTime"]
t_key = kms.describe_key(KeyId=kms.create_key()["KeyMetadata"]["KeyId"])["KeyMetadata"]["CreationDate"]
t_role = iam.create_role(RoleName=f"probe-p13-{s}", AssumeRolePolicyDocument=json.dumps({
    "Version": "2012-10-17", "Statement": []}))["Role"]["CreateDate"]
checks.expect(t_queue.isdigit(), f"SQS CreatedTimestamp {t_queue!r} (epoch seconds)")
checks.expect(t_bucket.microsecond == 0, f"S3 CreationDate {t_bucket.isoformat()} (whole seconds)")
checks.expect(bool(t_table and t_key and t_role), f"DynamoDB CreationDateTime {t_table}, KMS CreationDate {t_key}, "
              f"IAM CreateDate {t_role}")
time.sleep(1.2)
sqs.delete_queue(QueueUrl=sqs.get_queue_url(QueueName=q)["QueueUrl"])
s3.delete_bucket(Bucket=b)
sqs.create_queue(QueueName=q)
s3.create_bucket(Bucket=b)
t_queue2, t_bucket2 = queue_created(q), bucket_created(b)
checks.expect(int(t_queue2) > int(t_queue) and t_bucket2 > t_bucket,
              f"recreated after 1.2 s: queue {t_queue} -> {t_queue2}, bucket {t_bucket.isoformat()} -> {t_bucket2.isoformat()}")
checks.finish("creation times are returned for queues, buckets (whole seconds), tables, keys and roles, and a "
              "queue or bucket deleted and recreated gets a later creation second")
