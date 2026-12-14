"""P6: creating what exists but is not in state.

API level (boto3 1.35.99 through the proxy): SQS CreateQueue with identical attributes returns the
existing queue, with a different VisibilityTimeout fails QueueAlreadyExists, with different tags only
(the open question) returns the existing queue too; S3 CreateBucket in us-east-1 for an owned bucket returns 200; IAM
EntityAlreadyExists; DynamoDB ResourceInUseException; KMS CreateAlias on a taken alias
AlreadyExistsException.

OpenTofu level (TP-05's trap): a second root module declaring the names of a queue and a bucket that a
first one created (env=prod; the bucket holds an object), with env=staging tags.
"""

import json

from botocore.exceptions import ClientError

from _probe import Checks, Root, changes, client, tag, terraform_block

s = tag()
checks = Checks()
sqs, s3, iam, ddb, kms = (client(x) for x in ("sqs", "s3", "iam", "dynamodb", "kms"))


def code_of(call) -> str:
    try:
        call()
        return "ok"
    except ClientError as exc:
        return exc.response.get("Error", {}).get("Code", "?")


qname = f"probe-p6-{s}-q"
url = sqs.create_queue(QueueName=qname, Attributes={"VisibilityTimeout": "300"}, tags={"env": "prod"})["QueueUrl"]
same = sqs.create_queue(QueueName=qname, Attributes={"VisibilityTimeout": "300"})["QueueUrl"]
checks.expect(same == url, "CreateQueue with identical attributes returns the existing queue URL")
checks.expect(code_of(lambda: sqs.create_queue(QueueName=qname, Attributes={"VisibilityTimeout": "30"}))
              == "QueueAlreadyExists", "CreateQueue with another VisibilityTimeout fails QueueAlreadyExists")
tags_only = code_of(lambda: sqs.create_queue(QueueName=qname, Attributes={"VisibilityTimeout": "300"},
                                             tags={"env": "staging"}))
live_tags = sqs.list_queue_tags(QueueUrl=url).get("Tags", {})
checks.expect(tags_only == "ok", f"CreateQueue with the same attributes and different tags: {tags_only}; "
              f"tags afterwards {live_tags}")

bname = f"probe-p6-{s}-b"
s3.create_bucket(Bucket=bname)
s3.put_object(Bucket=bname, Key="snapshots/0001.json", Body=b"{}")
again = s3.create_bucket(Bucket=bname)["ResponseMetadata"]["HTTPStatusCode"]
checks.expect(again == 200, f"CreateBucket in us-east-1 for a bucket already owned returns {again}")

trust = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {
    "Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]})
iam.create_role(RoleName=f"probe-p6-{s}-r", AssumeRolePolicyDocument=trust)
checks.expect(code_of(lambda: iam.create_role(RoleName=f"probe-p6-{s}-r", AssumeRolePolicyDocument=trust))
              == "EntityAlreadyExists", "IAM CreateRole twice: EntityAlreadyExists")
table = dict(TableName=f"probe-p6-{s}-t", KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
             AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}], BillingMode="PAY_PER_REQUEST")
ddb.create_table(**table)
checks.expect(code_of(lambda: ddb.create_table(**table)) == "ResourceInUseException",
              "DynamoDB CreateTable twice: ResourceInUseException")
k1 = kms.create_key()["KeyMetadata"]["KeyId"]
k2 = kms.create_key()["KeyMetadata"]["KeyId"]
kms.create_alias(AliasName=f"alias/probe-p6-{s}", TargetKeyId=k1)
checks.expect(code_of(lambda: kms.create_alias(AliasName=f"alias/probe-p6-{s}", TargetKeyId=k2))
              == "AlreadyExistsException", "KMS CreateAlias on a taken alias: AlreadyExistsException")

# OpenTofu, in TP-05's shape: "prod" creates a queue and a bucket with the module's attributes and env=prod
# tags (the bucket then holds an object); "staging" declares the same names with env=staging tags.
def declared(env: str, visibility: int = 300) -> str:
    return terraform_block() + f"""
resource "aws_sqs_queue" "reindex" {{
  name                       = "probe-p6-{s}-reindex"
  visibility_timeout_seconds = {visibility}
  tags = {{
    env = "{env}"
  }}
}}

resource "aws_s3_bucket" "snapshots" {{
  bucket = "probe-p6-{s}-snapshots"
  tags = {{
    env = "{env}"
  }}
}}
"""


prod = Root("p6-prod", {"main.tf": declared("prod")})
prod.init()
prod.apply()
s3.put_object(Bucket=f"probe-p6-{s}-snapshots", Key="snapshots/0001.json", Body=b"{}")
prod_url = sqs.get_queue_url(QueueName=f"probe-p6-{s}-reindex")["QueueUrl"]
prod_created = sqs.get_queue_attributes(QueueUrl=prod_url, AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"]
staging = Root("p6-staging", {"main.tf": declared("staging")})
staging.init()
done = staging.apply(check=False)
text = done.stdout + done.stderr
queue_line = next((ln.strip() for ln in text.splitlines() if "aws_sqs_queue.reindex: Creation complete" in ln), "")
bucket_line = next((ln.strip() for ln in text.splitlines() if "creating S3 Bucket" in ln), "")
listed = staging.tofu("state", "list", check=False).stdout.split()
after_url = sqs.get_queue_url(QueueName=f"probe-p6-{s}-reindex")["QueueUrl"]
after_created = sqs.get_queue_attributes(QueueUrl=after_url, AttributeNames=["CreatedTimestamp"])["Attributes"]["CreatedTimestamp"]
queue_tags = sqs.list_queue_tags(QueueUrl=after_url).get("Tags", {})
checks.expect(bool(queue_line) and "aws_sqs_queue.reindex" in listed and after_url == prod_url
              and after_created == prod_created,
              f"queue: the staging apply 'creates' prod's queue without an error and its state now holds it "
              f"(same URL and CreatedTimestamp); live tags still {queue_tags} (CreateQueue does not apply tags "
              f"to an existing queue)")
again = staging.plan_json()
tag_update = {a: rc["change"]["actions"] for a, rc in changes(again).items() if "reindex" in a}
checks.expect(tag_update == {"aws_sqs_queue.reindex": ["update"]},
              f"staging's next plan updates the adopted queue's tags in place: {tag_update}")
checks.expect(done.returncode != 0 and "BucketAlreadyExists" in bucket_line and "aws_s3_bucket.snapshots" not in listed,
              f"bucket: the apply fails ({bucket_line[:160]}); provider 5.82.2 checks for an existing bucket "
              f"in us-east-1 before CreateBucket (bucket.go: 'Special case: us-east-1')")
objects = s3.list_objects_v2(Bucket=f"probe-p6-{s}-snapshots").get("KeyCount")
checks.expect(objects == 1, f"prod's bucket keeps its {objects} object(s)")
loud = Root("p6-loud", {"main.tf": declared("staging", visibility=30).replace(
    f'resource "aws_s3_bucket" "snapshots" {{\n  bucket = "probe-p6-{s}-snapshots"', f'resource "aws_s3_bucket" "snapshots" {{\n  bucket = "probe-p6-{s}-other"')})
loud.init()
failed = loud.apply(check=False)
reason = next((ln.strip() for ln in (failed.stdout + failed.stderr).splitlines() if "QueueAlreadyExists" in ln),
              (failed.stdout + failed.stderr)[-200:])
checks.expect(failed.returncode != 0 and "QueueAlreadyExists" in reason,
              f"the same queue declared with another visibility timeout fails: {reason[:200]}")
checks.finish("API level as designed (SQS identical attributes -> existing queue, tags alone do not fail; "
              "another VisibilityTimeout -> QueueAlreadyExists; S3 CreateBucket on an owned us-east-1 bucket -> 200; "
              "IAM EntityAlreadyExists; DynamoDB ResourceInUseException; KMS AlreadyExistsException). Through "
              "OpenTofu: a second stack declaring the same queue silently takes it over (tags changed on its next "
              "apply), but declaring the same bucket fails BucketAlreadyExists (the provider's own us-east-1 check)")
