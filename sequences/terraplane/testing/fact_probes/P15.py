"""P15: import ids: an SQS queue by the queue URL as LocalStack returns it, bucket sub-resources by
bucket name, DynamoDB tables and IAM roles by name, a KMS key by key id.

The objects are created with boto3, then imported with `import` blocks; the plan must import every
one of them, and after the apply a plan must be empty.
"""

import json

from _probe import Checks, Root, changes, client, tag, terraform_block

s = tag()
checks = Checks()
n = f"probe-p15-{s}"
sqs, s3, ddb, iam, kms = (client(x) for x in ("sqs", "s3", "dynamodb", "iam", "kms"))
url = sqs.create_queue(QueueName=f"{n}-q")["QueueUrl"]
s3.create_bucket(Bucket=f"{n}-b")
s3.put_bucket_versioning(Bucket=f"{n}-b", VersioningConfiguration={"Status": "Enabled"})
s3.put_public_access_block(Bucket=f"{n}-b", PublicAccessBlockConfiguration={
    "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
ddb.create_table(TableName=f"{n}-t", KeySchema=[{"AttributeName": "account_id", "KeyType": "HASH"},
                                               {"AttributeName": "entry_id", "KeyType": "RANGE"}],
                 AttributeDefinitions=[{"AttributeName": "account_id", "AttributeType": "S"},
                                       {"AttributeName": "entry_id", "AttributeType": "S"}],
                 BillingMode="PAY_PER_REQUEST")
trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                                                 "Action": "sts:AssumeRole"}]}
iam.create_role(RoleName=f"{n}-r", AssumeRolePolicyDocument=json.dumps(trust))
key_id = kms.create_key(Description=f"{n}-k")["KeyMetadata"]["KeyId"]
print(f"  - ids: queue {url}, key {key_id}", flush=True)
main = terraform_block() + f"""
import {{
  to = aws_sqs_queue.q
  id = "{url}"
}}

resource "aws_sqs_queue" "q" {{
  name = "{n}-q"
}}

import {{
  to = aws_s3_bucket.b
  id = "{n}-b"
}}

resource "aws_s3_bucket" "b" {{
  bucket = "{n}-b"
}}

import {{
  to = aws_s3_bucket_versioning.b
  id = "{n}-b"
}}

resource "aws_s3_bucket_versioning" "b" {{
  bucket = aws_s3_bucket.b.id
  versioning_configuration {{
    status = "Enabled"
  }}
}}

import {{
  to = aws_s3_bucket_public_access_block.b
  id = "{n}-b"
}}

resource "aws_s3_bucket_public_access_block" "b" {{
  bucket                  = aws_s3_bucket.b.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}}

import {{
  to = aws_dynamodb_table.t
  id = "{n}-t"
}}

resource "aws_dynamodb_table" "t" {{
  name         = "{n}-t"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "account_id"
  range_key    = "entry_id"

  attribute {{
    name = "account_id"
    type = "S"
  }}

  attribute {{
    name = "entry_id"
    type = "S"
  }}
}}

import {{
  to = aws_iam_role.r
  id = "{n}-r"
}}

resource "aws_iam_role" "r" {{
  name               = "{n}-r"
  assume_role_policy = {json.dumps(json.dumps(trust))}
}}

import {{
  to = aws_kms_key.k
  id = "{key_id}"
}}

resource "aws_kms_key" "k" {{
  description = "{n}-k"
}}
"""
root = Root("p15", {"main.tf": main})
root.init()
plan = root.plan_json()
if "_error" in plan:
    checks.expect(False, f"plan with import blocks failed: {plan['_error'][-1000:]}")
    checks.finish("import plan failed")
imports = {rc["address"]: ((rc["change"].get("importing") or {}).get("id"), rc["change"]["actions"])
           for rc in plan["resource_changes"]}
for address, (iid, acts) in sorted(imports.items()):
    checks.expect(iid is not None and "delete" not in acts and "create" not in acts,
                  f"{address}: importing id {iid}, actions {acts}")
done = root.apply(check=False)
checks.expect(done.returncode == 0, f"the import apply: exit {done.returncode}"
              + ("" if done.returncode == 0 else done.stdout[-800:] + done.stderr[-800:]))
after = changes(root.plan_json())
checks.expect(not after, f"after the import a plan is empty: { {a: rc['change']['actions'] for a, rc in after.items()} }")
checks.finish("import ids: queue URL as returned by LocalStack; bucket, versioning and public access block by "
              "bucket name; table and role by name; KMS key by key id")
